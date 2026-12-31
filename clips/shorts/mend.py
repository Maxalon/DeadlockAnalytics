"""Finds the bad moments in a job's videos and has only those filmed again.

    python -m shorts.mend <job.json> <again.json>

One round: puts the pieces of the round before (if any) into their videos, looks at every video, and
    exit 0   all of them are in order
    exit 3   <again.json> is a job that films the bad moments again; render it and run this again
             (what belongs where is kept next to it, the renderer takes no keys of ours)
The videos' clips have to start and end at ticks ("1234t"). DLR_FILM_FPS is the rate they were filmed at.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from itertools import islice
from pathlib import Path

from . import inspect

WORK = Path(os.environ.get("CLIPS_DIR", "/work"))
TICKS_PER_S = 64
PAD = 12  # good frames filmed around a bad moment, to fit the piece in by
SLIP = 4  # how many frames a piece may be off by
JOIN = 48  # bad frames closer than this are one moment


def output(video: dict) -> str:
    return video["output"] if isinstance(video["output"], str) else video["output"]["path"]


def local(path: str) -> Path:
    """Where this container has what the renderer calls /output/..."""
    return WORK / path.lstrip("/")


def moments(bad: list[int]) -> list[tuple[int, int]]:
    """Bad frames as [first, last] spans."""
    out: list[tuple[int, int]] = []
    for i in sorted(bad):
        if out and i - out[-1][1] <= JOIN:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


def piece(video: dict, span: tuple[int, int], n: int, film_fps: int) -> tuple[dict, dict]:
    """The renderer's job for one moment, and its place: `first` is the video's frame it starts at."""
    per_tick = film_fps // TICKS_PER_S
    start = int(video["clip"]["start"].rstrip("t"))
    a, b = (span[0] - PAD) // per_tick, -(-(span[1] + 1 + PAD) // per_tick)
    again = dict(video)
    path = output(video).removesuffix(".mp4") + f".again-{n}.mp4"
    again["output"] = path if isinstance(video["output"], str) else video["output"] | {"path": path}
    again["name"] = f"{video['name']}-again-{n}"
    again["clip"] = {"start": f"{start + a}t", "end": f"{start + b}t"}
    return again, {"video": output(video), "piece": path, "first": a * per_tick, "span": list(span)}


def length(place: dict, film_fps: int) -> int:
    """How many frames the piece has if the game got through all of it."""
    per_tick = film_fps // TICKS_PER_S
    return -(-(place["span"][1] + 1 + PAD) // per_tick) * per_tick - place["first"]


def whole_pieces(places: list[dict], film_fps: int) -> list[tuple[dict, list]]:
    """The pieces that can be used, with their pictures. The game sometimes crashes in the middle of one;
    its moment stays bad and is filmed again in the next round."""
    out = []
    for place in places:
        path = local(place["piece"])
        try:
            pics = inspect.frames(str(path)) if path.exists() else []
        except subprocess.CalledProcessError:
            pics = []
        if len(pics) >= length(place, film_fps):
            out.append((place, pics))
        else:
            path.unlink(missing_ok=True)
    return out


def slip(whole: list, part: list, first: int, span: tuple[int, int]) -> int:
    """By how many frames the piece is off, judged by the good frames around the bad ones."""

    def off(s: int) -> float:
        pairs = [
            (part[i], whole[first + i + s])
            for i in range(len(part))
            if 0 <= first + i + s < len(whole) and not span[0] - 1 <= first + i + s <= span[1] + 1
        ]
        return sum(inspect.difference(a, b) for a, b in pairs) / len(pairs) if pairs else float("inf")

    return min(range(-SLIP, SLIP + 1), key=lambda s: (off(s), abs(s)))


def cuts(total: int, pieces: list[tuple[int, tuple[int, int], int]]) -> list[tuple[int, int, int]]:
    """(input, from, to) for the whole video; input 0 is the video, 1.. are the pieces (first, span, slip)."""
    out, at = [], 0
    for n, (first, span, s) in sorted(enumerate(pieces, 1), key=lambda p: p[1][1]):
        if span[0] > at:
            out.append((0, at, span[0]))
        out.append((n, span[0] - first - s, span[1] + 1 - first - s))
        at = span[1] + 1
    if at < total:
        out.append((0, at, total))
    return out


def probe(path: Path) -> dict:
    keys = "width,height,r_frame_rate"
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", f"stream={keys}", "-of", "json"]
    return json.loads(subprocess.check_output([*cmd, str(path)]))["streams"][0]


def rate(path: Path) -> int:
    top, bottom = probe(path)["r_frame_rate"].split("/")
    return round(int(top) / int(bottom))


def raw(path: Path, size: int):
    """The video's pictures one after the other, as they come out of the decoder."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as decoder:
        try:
            while len(pic := decoder.stdout.read(size)) == size:
                yield pic
        finally:
            decoder.kill()


def put_in(video: Path, pieces: list[tuple[dict, list]]) -> None:
    """The video with its bad moments replaced; the old one stays until the new one is whole.

    One picture at a time: a 4K video and all its pieces open at once don't fit in memory."""
    paths = [local(p["piece"]) for p, _ in pieces]
    whole = inspect.frames(str(video))
    places = []
    for p, pics in pieces:
        first, span = p["first"], tuple(p["span"])
        places.append((first, span, slip(whole, pics, first, span)))
    about = probe(video)
    size = about["width"] * about["height"] * 3 // 2
    shape = ["-s", f"{about['width']}x{about['height']}", "-r", str(rate(video))]
    new = video.with_suffix(".mended.mp4")
    source = ["-f", "rawvideo", "-pix_fmt", "yuv420p", *shape, "-i", "-"]
    target = ["-c:v", "libx264", "-crf", "13", "-preset", "fast", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    encoder = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *source, *target, str(new)], stdin=subprocess.PIPE)
    own, at, written = raw(video, size), 0, 0
    with encoder:
        for n, a, b in cuts(len(whole), places):
            if n:
                pics = islice(raw(paths[n - 1], size), a, b)
            else:
                pics, at = islice(own, a - at, b - at), b
            for pic in pics:
                encoder.stdin.write(pic)
                written += 1
    own.close()
    if encoder.returncode or written != len(whole):
        raise RuntimeError(f"{video.name}: {written} of {len(whole)} frames put together")
    new.rename(video)
    for path in paths:
        path.unlink()


def bad_frames(path: Path) -> tuple[list[int], list[str]]:
    """The frames to film again, and what is wrong in words; both empty if the video is in order."""
    pics = inspect.frames(str(path))
    old, hitches = inspect.faults(pics)
    wrong = inspect.verdict(old, hitches, len(pics), rate(path))
    return (sorted(old + (hitches if len(wrong) > bool(old) else [])) if wrong else []), wrong


def main() -> int:
    job_path, again_path = Path(sys.argv[1]), Path(sys.argv[2])
    film_fps = int(os.environ.get("DLR_FILM_FPS") or TICKS_PER_S)
    job = json.loads(job_path.read_text(encoding="utf-8"))
    places_path = again_path.with_suffix(".places")
    before = json.loads(places_path.read_text(encoding="utf-8")) if places_path.exists() else []
    again_path.unlink(missing_ok=True)
    places_path.unlink(missing_ok=True)
    videos, places = [], []
    for video in job["videos"]:
        path = local(output(video))
        pieces = whole_pieces([p for p in before if p["video"] == output(video)], film_fps)
        if pieces:
            put_in(path, pieces)
        bad, wrong = bad_frames(path)
        print("\n".join(f"{video['name']}: {w}" for w in wrong) or f"{video['name']}: every frame in order", flush=True)
        for n, span in enumerate(moments(bad), 1):
            again, place = piece(video, span, n, film_fps)
            videos.append(again)
            places.append(place)
    if not videos:
        return 0
    again_path.write_text(json.dumps(job | {"videos": videos}, indent=2), encoding="utf-8")
    places_path.write_text(json.dumps(places), encoding="utf-8")
    return 3


if __name__ == "__main__":
    sys.exit(main())

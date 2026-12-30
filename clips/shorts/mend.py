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


def rate(path: Path) -> int:
    probe = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate"]
    top, bottom = subprocess.check_output([*probe, "-of", "csv=p=0", str(path)], text=True).strip().split("/")
    return round(int(top) / int(bottom))


def put_in(video: Path, pieces: list[dict]) -> None:
    """The video with its bad moments replaced; the old one stays until the new one is whole."""
    paths = [local(p["piece"]) for p in pieces]
    whole = inspect.frames(str(video))
    places = []
    for p, path in zip(pieces, paths, strict=True):
        first, span = p["first"], tuple(p["span"])
        places.append((first, span, slip(whole, inspect.frames(str(path)), first, span)))
    parts = cuts(len(whole), places)
    own = [i for i, part in enumerate(parts) if part[0] == 0]
    graph = [f"[0:v]split={len(own)}" + "".join(f"[w{i}]" for i in own)] if own else []
    graph += [
        f"[{f'w{i}' if n == 0 else f'{n}:v'}]trim=start_frame={a}:end_frame={b},setpts=PTS-STARTPTS[c{i}]"
        for i, (n, a, b) in enumerate(parts)
    ]
    fps = rate(video)
    graph.append("".join(f"[c{i}]" for i in range(len(parts))) + f"concat=n={len(parts)},setpts=N/({fps}*TB)[v]")
    new = video.with_suffix(".mended.mp4")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y"]
        + [arg for path in (video, *paths) for arg in ("-i", str(path))]
        + ["-filter_complex", ";".join(graph), "-map", "[v]", "-r", str(fps), "-c:v", "libx264", "-crf", "13"]
        + ["-preset", "fast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(new)],
        check=True,
    )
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
        pieces = [p for p in before if p["video"] == output(video) and local(p["piece"]).exists()]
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

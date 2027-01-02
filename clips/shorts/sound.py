"""A short's sound: recorded from the game in a run of its own, then laid under the finished cut.

The picture is filmed at about 2 frames a second, and sound can't be slowed down like that. So the same moments
are played once more in real time, tiny and plain, and only the sound of that is used. The camera is the same,
since it is also where the game listens from.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import film

TICKS_PER_S = 64
ROOM_S = 1.0  # recorded before and after every clip, for the blends and the last picture
BLEND_S = 0.06  # one clip's sound goes over into the next one's
END_S = 0.6  # the last one fades away
EVEN = 0.7  # how far a quiet clip is brought up to the loudest one: in the game a fight is 30 dB over a quiet street
LOUDNESS, PEAK = -14.0, 0.84  # LUFS, what the video apps level to; and -1.5 dB


def job(spans: list[tuple[int, int]], account: int, demo: str, folder: str) -> dict:
    """The renderer's job for the sound of these clips (ticks), with room around each."""
    room = round(ROOM_S * TICKS_PER_S)
    made = film.job({f"{a - room}-{b + room}": (a - room, b + room) for a, b in spans}, account, demo, folder, "low")
    # The smallest upright picture the renderer makes. Before the clip it needs time to find out how sound and
    # picture lie to each other.
    made["defaults"] |= {"audio": True, "resolution": {"width": 320, "height": 568}, "preroll": "3s"}
    return made


def length(path: Path) -> float:
    """Seconds of sound in a file, 0 if there is none."""
    ask = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration", "-of", "csv=p=0"]
    try:
        return float(subprocess.run([*ask, str(path)], capture_output=True, text=True).stdout.strip().strip(","))
    except ValueError:
        return 0.0


def recorded(folder: Path) -> list[str]:
    """The recordings that are whole, by name."""
    out = []
    for path in folder.glob("*-*.mp4"):
        if m := re.fullmatch(r"(\d+)-(\d+)", path.stem):
            if length(path) > (int(m[2]) - int(m[1])) / TICKS_PER_S - 0.1:
                out.append(path.stem)
    return out


def missing(spans: list[tuple[int, int]], folder: Path) -> list[tuple[int, int]]:
    names = recorded(folder)
    return [s for s in dict.fromkeys(spans) if not film.covering(names, s)]


def gains(louds: list[float]) -> list[float]:
    """dB to turn each clip up by, so that the quiet ones are heard on a phone and the loud ones stay louder."""
    return [EVEN * (max(louds) - max(loud, -60.0)) for loud in louds]


def mix(clips: list[tuple[str, tuple[int, int]]], lengths: list[float], total: float, louder: list[float]) -> str:
    """ffmpeg's filters for the sound of the clips one after the other, each (name of its recording, ticks) as
    input 0, 1, ...; `lengths` as they play in the video, which is a little slower than the match."""
    out, at = [], 0.0
    for n, ((name, (a, b)), plays) in enumerate(zip(clips, lengths, strict=True)):
        first, last = (int(x) for x in name.split("-"))
        slower = (b - a) / TICKS_PER_S / plays
        before = min(BLEND_S / 2, at, (a - first) / TICKS_PER_S / slower)
        ends = n == len(clips) - 1
        after = min(total - at - plays if ends else BLEND_S / 2, (last - b) / TICKS_PER_S / slower)
        whole, fade = before + plays + after, min(END_S, after) if ends else BLEND_S
        start = (a - first) / TICKS_PER_S - before * slower
        out.append(
            f"[{n}:a]atrim=start={start:.4f}:duration={whole * slower:.4f},asetpts=PTS-STARTPTS,"
            f"atempo={slower:.5f},volume={louder[n]:.2f}dB,afade=t=in:d={BLEND_S if before else 0.01},"
            f"afade=t=out:st={whole - fade:.4f}:d={fade:.4f},adelay={round((at - before) * 1000)}:all=1[s{n}]"
        )
        at += plays
    joined = "".join(f"[s{n}]" for n in range(len(clips)))
    return ";".join([*out, f"{joined}amix=inputs={len(clips)}:normalize=0,apad,atrim=duration={total:.4f}[mix]"])


def lay(clips: list[tuple[str, tuple[int, int]]], lengths: list[float], total: float, folder: Path, to: Path) -> None:
    """The short's whole sound as a file, as loud as the video apps want it."""
    inputs = [x for name, _ in clips for x in ("-i", str(folder / f"{name}.mp4"))]
    plain = to.with_suffix(".mix.wav")
    run = ["ffmpeg", "-v", "error", "-y"]
    try:
        louds = []
        for name, (a, b) in clips:
            part = ["-ss", str((a - int(name.split("-")[0])) / TICKS_PER_S), "-t", str((b - a) / TICKS_PER_S)]
            louds.append(loudness(folder / f"{name}.mp4", part))
        if max(louds) < -60:
            raise LookupError("the recordings are silent")
        filters = mix(clips, lengths, total, gains(louds))
        # Floating point: loud scenes go over the top before they are levelled.
        subprocess.run(
            [*run, *inputs, "-filter_complex", filters, "-map", "[mix]", "-c:a", "pcm_f32le", plain], check=True
        )
        level = f"volume={LOUDNESS - loudness(plain):.2f}dB,alimiter=limit={PEAK}:level=disabled"
        subprocess.run([*run, "-i", plain, "-af", level, "-ar", "48000", to], check=True)
    finally:
        plain.unlink(missing_ok=True)


def loudness(path: Path, part: list[str] | None = None) -> float:
    """In LUFS, -inf for silence."""
    ask = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        *(part or []),
        "-i",
        path,
        "-vn",
        "-af",
        "loudnorm=print_format=json",
        "-f",
        "null",
        "-",
    ]
    said = subprocess.run(ask, capture_output=True, text=True, check=True).stderr
    return float(json.loads(said[said.rindex("{") : said.rindex("}") + 1])["input_i"])

"""From a checked plan to a file: the renderer's job, and what is put over the finished clips."""

from __future__ import annotations

import re

from .check import seconds
from .timeline import Timeline, clock

WIDTH, HEIGHT = 1080, 1920
TITLE_S = 2.5  # at most; a caption before that takes its place
CHAT_Y = 860  # where the chat's strip starts: below YOU, above what the apps put over a video's lower end
# The renderer writes BT.601 and doesn't say so; players take HD video for BT.709 and show wrong colours.
COLOURS = (
    "scale=in_color_matrix=bt601:out_color_matrix=bt709:in_range=tv:out_range=tv,"
    "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
)
# The game's camera snaps between two heights (86 and 55) when the player crouches; somebody crouching at a
# friend to say hello makes the whole picture jump several times a second. One height for both.
STEADY = ["citadel_camera_override_pivot_z_offset 86", "citadel_camera_override_pivot_z_offset_crouching 86"]

ASS = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, \
Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Barlow,80,&H00DDEFFF,&H00100C0A,&H80000000,-1,1,6,2,8,90,90,260,1
Style: Title,Barlow,98,&H00DDEFFF,&H00100C0A,&H80000000,-1,1,7,3,8,90,90,260,1

[Events]
Format: Layer, Start, End, Style, Text
"""


def ticks(clip: dict, line: Timeline) -> tuple[int, int]:
    """Ticks and not the clock: the same moment for both programs, whatever they make of pauses."""
    return line.tick_at(seconds(clip["start"])), line.tick_at(seconds(clip["end"]))


def job(clips: dict[str, tuple[int, int]], account: int, demo: str, folder: str, quality: str = "high") -> dict:
    """One video per clip (name: ticks), all in one start of the game. JSON is YAML, so it can be written as is."""
    return {
        "defaults": {
            "demo": demo,
            "resolution": {"width": WIDTH, "height": HEIGHT},
            "graphics": quality,
            "audio": False,
            "hud": False,
            "camera": {"type": "player", "target": {"account_id": account}, "distance": 270, "fov": 90},
            "console": STEADY,
        },
        "videos": [
            {"name": name, "clip": {"start": f"{a}t", "end": f"{b}t"}, "output": f"{folder}/{name}.mp4"}
            for name, (a, b) in clips.items()
        ],
    }


def covering(names: list[str], span: tuple[int, int]) -> str | None:
    """The footage ("<first tick>-<last tick>") that has this span in it, the shortest."""
    found = [(int(m[2]) - int(m[1]), n) for n in names if (m := re.fullmatch(r"(\d+)-(\d+)", n))]
    fits = [(size, n) for size, n in found if int(n.split("-")[0]) <= span[0] and span[1] <= int(n.split("-")[1])]
    return min(fits)[1] if fits else None


def messages(plan: dict, line: Timeline, lengths: list[float]) -> list[tuple[float, str, str, str]]:
    """The chat messages the plan names: (second of the video, hero, side, text)."""
    events = {e.id: e for e in line.events}
    out, at = {}, 0.0
    for clip, length in zip(plan["clips"], lengths, strict=True):
        a, b = ticks(clip, line)
        for e in (events[ref] for ref in clip["events"]):
            if said := e.said():
                out[e.id] = (at + length * min(1.0, max(0.0, (e.tick - a) / (b - a))), *said)
        at += length
    return sorted(out.values())


def captions(plan: dict, lengths: list[float]) -> str:
    """Subtitles (ASS) for the clips one after the other; `lengths` as rendered, in seconds."""
    rows, at, title = [], 0.0, min(TITLE_S, sum(lengths))
    for clip, length in zip(plan["clips"], lengths, strict=True):
        if clip["caption"].strip():
            title = min(title, at)
            rows.append(
                f"Dialogue: 0,{_time(at + 0.05)},{_time(at + length - 0.05)},Caption,"
                f"{{\\fad(80,60)}}{_safe(clip['caption'])}"
            )
        at += length
    return ASS + "\n".join(
        [f"Dialogue: 1,{_time(0)},{_time(title)},Title,{{\\fad(0,120)}}{_safe(plan['title'])}", *rows, ""]
    )


def _time(s: float) -> str:
    cs = round(max(0.0, s) * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _safe(text: str) -> str:
    """Text only: braces and backslashes would be commands to the subtitle renderer."""
    return " ".join(text.replace("\\", "/").replace("{", "(").replace("}", ")").split())


def show(plan: dict, line: Timeline) -> str:
    """The plan as text for a person to say yes or no to."""
    events = {e.id: e for e in line.events}
    total = sum(seconds(c["end"]) - seconds(c["start"]) for c in plan["clips"])
    out = [f"“{plan['title']}”  ({plan['vibe']}, {total:.0f} s)", plan["story"], ""]
    for n, c in enumerate(plan["clips"], 1):
        length = seconds(c["end"]) - seconds(c["start"])
        out.append(
            f"{n}. {clock(seconds(c['start']))}-{clock(seconds(c['end']))} ({length:.1f} s)  {c['caption']}".rstrip()
        )
        out += [f"     {events[e].line()}" for e in c["events"]]
    return "\n".join(out)

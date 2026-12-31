"""From a checked plan to a file: the renderer's job, and the captions over the finished clips."""

from __future__ import annotations

from .check import seconds
from .timeline import Timeline, clock

WIDTH, HEIGHT = 1080, 1920
TITLE_S = 2.8
# The renderer writes BT.601 and doesn't say so; players take HD video for BT.709 and show wrong colours.
COLOURS = "scale=in_color_matrix=bt601:out_color_matrix=bt709:in_range=tv:out_range=tv"
COLOUR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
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
Style: Caption,Barlow,76,&H00DDEFFF,&H00100C0A,&H80000000,-1,1,6,2,2,110,150,470,1
Style: Title,Barlow,98,&H00DDEFFF,&H00100C0A,&H80000000,-1,1,7,3,8,90,90,260,1

[Events]
Format: Layer, Start, End, Style, Text
"""


def job(plan: dict, line: Timeline, account: int, demo: str, folder: str, quality: str = "high") -> dict:
    """One video per clip, all in one start of the game. JSON is YAML, so it can be written as is."""
    videos = []
    for n, clip in enumerate(plan["clips"], 1):
        # Ticks and not the clock: the same moment for both programs, whatever they make of pauses.
        start, end = (f"{line.tick_at(seconds(clip[key]))}t" for key in ("start", "end"))
        videos.append({"name": f"part-{n}", "clip": {"start": start, "end": end}, "output": f"{folder}/part-{n}.mp4"})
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
        "videos": videos,
    }


def captions(plan: dict, lengths: list[float]) -> str:
    """Subtitles (ASS) for the clips one after the other; `lengths` as rendered, in seconds."""
    rows, at = [f"Dialogue: 1,{_time(0)},{_time(TITLE_S)},Title,{{\\fad(150,250)}}{_safe(plan['title'])}"], 0.0
    for clip, length in zip(plan["clips"], lengths, strict=True):
        rows.append(
            f"Dialogue: 0,{_time(at + 0.1)},{_time(at + length - 0.05)},Caption,"
            f"{{\\fad(120,80)}}{_safe(clip['caption'])}"
        )
        at += length
    return ASS + "\n".join(rows) + "\n"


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
        out.append(f"{n}. {clock(seconds(c['start']))}-{clock(seconds(c['end']))} ({length:.1f} s)  {c['caption']}")
        out += [f"     {events[e].line()}" for e in c["events"]]
    return "\n".join(out)

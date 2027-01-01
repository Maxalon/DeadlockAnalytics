"""Holds a plan against the timeline it was made from: nothing gets rendered that didn't happen.

`problems(plan, timeline)` lists what is wrong, in words that can go back to whoever wrote the
plan; an empty list means every time and every event is real.
"""

from __future__ import annotations

import math
import re

from .chat import reading_s
from .timeline import MULTI, Timeline, clock

CLIPS = (4, 12)
CLIP_S = (1.2, 6.0)
TOTAL_S = 32.0
# Waiting for something to happen, at most: before a message, before anything else, between two events of a
# clip (longer than that is two clips), and after the last one.
LEAD_CHAT_S, LEAD_S, BETWEEN_S, TAIL_S = 1.0, 2.5, 1.5, 2.0
HOLD_S = 0.8  # the last picture stays for this long, for the last message to be read
CAPTION_LETTERS = 50
LETTERS_PER_S = 20  # that one can read
TITLE_LETTERS = 60
DEAD_S = 3.0  # of a clip: enough for a funny death, not for a grey screen
BODY_S = 3.5  # the camera stays with a body for 4 s, then it is elsewhere; `dead` may start half a second late

QUOTED = re.compile(r"[\"“”„«»]([^\"“”„«»]+)[\"“”„«»]")
MULTI_WORDS = {
    re.compile(rf"\b{word}[\s-]*(kill)", re.I): size
    for word, size in {"double": 2, "triple": 3, "quadra": 4, "penta": 5}.items()
}


def seconds(text: str) -> float | None:
    """ "30:48.5" as seconds; None for anything else."""
    m = re.fullmatch(r"(\d{1,3}):([0-5]\d(?:\.\d+)?)", str(text).strip())
    return int(m[1]) * 60 + float(m[2]) if m else None


def problems(plan: dict, line: Timeline) -> list[str]:
    out: list[str] = []
    clips = plan.get("clips") or []
    events = {e.id: e for e in line.events}
    chat = [e for e in line.events if e.kind == "ALL-CHAT"]
    if not CLIPS[0] <= len(clips) <= CLIPS[1]:
        out.append(f"{len(clips)} clips; it has to be {CLIPS[0]} to {CLIPS[1]}")
    if clips and (clips[0].get("caption") or "").strip():
        out.append("clip 1: no caption there, the title stands in its place")
    title = plan.get("title") or ""
    if not title.strip() or len(title) > TITLE_LETTERS:
        out.append(f"the title needs 1 to {TITLE_LETTERS} letters")
    out += [f"title: {p}" for p in _quotes(title, chat)]

    taken: list[tuple[float, float, int]] = []
    total = 0.0
    for n, clip in enumerate(clips, 1):
        start, end = seconds(clip.get("start")), seconds(clip.get("end"))
        if start is None or end is None:
            out.append(f"clip {n}: start and end have to look like 30:48.5")
            continue
        bad = [f"clip {n}: {p}" for p in _clip(clip, start, end, events, line)]
        for a, b, other in taken:
            if start < b and a < end:
                bad.append(f"clip {n}: overlaps clip {other}")
        taken.append((start, end, n))
        total += max(0.0, end - start)
        out += bad
    if total > TOTAL_S:
        out.append(f"all clips together last {total:.0f} s; at most {TOTAL_S:.0f}")
    return out + _last_words(clips, events)


def _last_words(clips: list[dict], events: dict) -> list[str]:
    """A message stays on screen over the cuts that follow, but the video has to go on for long enough."""
    out, left = [], HOLD_S
    for n, clip in reversed(list(enumerate(clips, 1))):
        start, end = seconds(clip.get("start")), seconds(clip.get("end"))
        if start is None or end is None:
            break
        for e in (events[ref] for ref in clip.get("events") or [] if ref in events):
            said = e.said()
            if said and start <= e.t <= end and end - e.t + left < reading_s(said[2]):
                out.append(
                    f"clip {n}: the video is over before one can read {e.id}; it needs {reading_s(said[2]):.1f} s"
                )
        left += end - start
    return out


def _waits(named: list, start: float, end: float) -> list[str]:
    """Where a clip only waits."""
    out, at = [], start
    for e in sorted(named, key=lambda e: e.t):
        most = BETWEEN_S if at > start else LEAD_CHAT_S if e.kind == "ALL-CHAT" else LEAD_S
        if e.t - at > most + 0.05:
            what = "cut it in two there" if at > start else "start it later"
            out.append(f"nothing happens for {e.t - at:.1f} s before {e.id}, at most {most:.1f}: {what}")
        at = max(at, min(e.end or e.t, end))
    if named and end - at > TAIL_S + 0.05:
        out.append(f"goes on for {end - at:.1f} s after its last event, at most {TAIL_S:.1f}")
    return out


def _clip(clip: dict, start: float, end: float, events: dict, line: Timeline) -> list[str]:
    out = []
    if not 0 <= start < end <= line.duration:
        return [f"{clock(start)}-{clock(end)} is not in the match (0:00 to {clock(line.duration)})"]
    if not CLIP_S[0] <= end - start <= CLIP_S[1]:
        out.append(f"lasts {end - start:.1f} s; {CLIP_S[0]} to {CLIP_S[1]:.0f} are allowed")
    for t in line.pauses:
        # The clock stands still there while the replay runs on, for minutes.
        if start < math.ceil(t) and t < end:
            out.append(f"runs through the pause at {clock(t)}")
    dead = sum(max(0.0, min(end, b) - max(start, a)) for a, b in line.dead)
    if dead > DEAD_S:
        out.append(f"YOU are dead for {dead:.0f} s of it, and the camera follows YOU")

    for a, b in line.dead:
        if start < b and end > a + BODY_S + 0.05:
            out.append(f"the camera leaves YOUR body at {clock(a + BODY_S)}, end before that or start after {clock(b)}")

    named = []
    for ref in clip.get("events") or []:
        e = events.get(ref)
        if e is None:
            out.append(f"there is no event {ref}")
        elif (e.end or e.t) < start or e.t > end:
            out.append(f"{ref} is at {clock(e.t)}, outside of the clip")
        else:
            named.append(e)
    if not named:
        out.append("names no event that is in it")
    elif not any(e.near for e in named):
        out.append("everything in it happens far from YOU, out of the picture")
    out += _waits(named, start, end)

    caption = clip.get("caption") or ""
    if len(caption) > CAPTION_LETTERS:
        out.append(f"the caption has more than {CAPTION_LETTERS} letters")
    elif len(caption) > LETTERS_PER_S * (end - start):
        out.append(f"nobody can read the caption in {end - start:.1f} s, {LETTERS_PER_S} letters a second at most")
    if QUOTED.search(caption):
        out.append("the caption quotes; the chat itself is on screen, so name its event instead")
    there = {h for e in named for h in e.heroes}
    said = " ".join(e.text for e in named if e.kind == "ALL-CHAT").lower()
    for name in {h for team in line.teams.values() for h in team} - there:
        if name.lower() in said:
            continue  # talked about in the chat that is shown
        if re.search(rf"\b{re.escape(name)}\b", caption, re.I):
            out.append(f"the caption speaks of {name}, who is in none of the named events")
    for word, size in MULTI_WORDS.items():
        if word.search(caption) and not any(e.kind == "MULTI" and e.text.startswith(MULTI[size]) for e in named):
            out.append(f"the caption speaks of a {MULTI[size].lower()}, but none is named")
    return out


def _quotes(text: str, chat: list) -> list[str]:
    """What stands in quotation marks has to have been written, by the letter."""
    said = [_plain(e.text) for e in chat]
    return [
        f"nobody wrote “{q}” in the all-chat named here"
        for q in QUOTED.findall(text)
        if not any(_plain(q) in s for s in said)
    ]


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", text.lower()).split())

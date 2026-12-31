"""The steps of `clips/short`, run inside its container (see clips/README.md):

fetch <match> [--salts JSON]     the replay, into /work/demos
ask <match> [--hint TEXT]        the timeline and the question for Claude, into /work/shorts/<match>
answer <match> [--hint TEXT]     checks the answer: the plan, or exit code 3 and a new question
job <match>                      the renderer's job for the plan, checked again
finish <match>                   the rendered clips with captions, as short.mp4
"""

from __future__ import annotations

import argparse
import bz2
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import check, director, film, inspect
from .timeline import Timeline, read

WORK = Path(os.environ.get("CLIPS_DIR", "/work"))
API = "https://api.deadlock-api.com/v1"
AGENT = {"User-Agent": "DeadlockAnalytics (self-hosted)"}


def get(url: str, timeout: float = 60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout)


def fetch(match: int, salts: str | None) -> None:
    demo = WORK / "demos" / f"{match}.dem"
    if demo.exists():
        return
    s = json.loads(salts) if salts else json.load(get(f"{API}/matches/{match}/salts"))
    if not s.get("replay_salt"):
        sys.exit(f"no key for the replay of match {match} (yet)")
    url = f"http://replay{int(s['cluster_id'])}.valve.net/1422450/{match}_{int(s['replay_salt'])}.dem.bz2"
    part = demo.with_suffix(".part")
    try:
        with get(url) as resp, open(part, "wb") as out:
            unpack(resp, out)
        part.rename(demo)  # only a whole replay gets the name
    finally:
        part.unlink(missing_ok=True)


def unpack(resp, out) -> None:
    """Valve's replays are called .bz2 and are bzip2 or zstd."""
    head = resp.read(4)
    if head[:3] == b"BZh":
        unpacker = bz2.BZ2Decompressor()
    else:
        import zstandard

        unpacker = zstandard.ZstdDecompressor().decompressobj()
    chunk = head
    while chunk:
        out.write(unpacker.decompress(chunk))
        chunk = resp.read(1 << 20)
    if not unpacker.eof:
        sys.exit("the replay's download was cut off")


def names() -> dict:
    items = json.load(get(f"{API}/assets/items?language=english"))
    heroes = json.load(get(f"{API}/assets/heroes?language=english"))
    return {
        "heroes": {h["id"]: h["name"] for h in heroes},
        "ultimates": {i["id"]: i["name"] for i in items if i.get("ability_type") == "ultimate"},
        "abilities": {i["id"]: i["name"] for i in items},
    }


def leavers(match: int) -> dict[int, float]:
    """Who left and when is in the match's results, not in the replay."""
    try:
        info = json.load(get(f"{API}/matches/{match}/metadata"))
    except (urllib.error.URLError, TimeoutError, ValueError) as err:
        print(f"no match results ({err}): the timeline goes without leavers", file=sys.stderr)
        return {}
    players = info.get("match_info", info).get("players", [])
    return {p["hero_id"]: p["abandon_match_time_s"] for p in players if p.get("abandon_match_time_s")}


def ask(match: int, account: int, hint: str) -> None:
    folder = WORK / "shorts" / str(match)
    folder.mkdir(parents=True, exist_ok=True)
    line = read(str(WORK / "demos" / f"{match}.dem"), names(), account, leavers(match))
    line.save(folder / "timeline.json")
    (folder / "timeline.txt").write_text(line.text(), encoding="utf-8")
    (folder / "system.txt").write_text(director.SYSTEM, encoding="utf-8")
    (folder / "schema.json").write_text(json.dumps(director.SCHEMA), encoding="utf-8")
    (folder / "question.txt").write_text(director.question(line, hint), encoding="utf-8")


def answer(match: int, hint: str) -> int:
    folder = WORK / "shorts" / str(match)
    line = Timeline.load(folder / "timeline.json")
    made, wrong = director.judge((folder / "answer.json").read_text(encoding="utf-8"), line)
    if wrong:
        print("Not true to the timeline:\n  " + "\n  ".join(wrong))
        (folder / "question.txt").write_text(director.question(line, hint, made, wrong), encoding="utf-8")
        return 3
    (folder / "plan.json").write_text(json.dumps(made, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + film.show(made, line))
    return 0


def load(match: int) -> tuple[Path, dict, Timeline]:
    """A plan may have been edited by hand since: it is checked again before it is used."""
    folder = WORK / "shorts" / str(match)
    if not (folder / "plan.json").exists():
        sys.exit(f"match {match} has no plan yet")
    line = Timeline.load(folder / "timeline.json")
    made = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    wrong = check.problems(made, line)
    if wrong:
        sys.exit("The plan doesn't hold:\n  " + "\n  ".join(wrong))
    return folder, made, line


def job(match: int, account: int) -> None:
    _, made, line = load(match)
    out = WORK / "jobs" / "short" / f"{match}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    parts = WORK / "output" / f"short-{match}"
    parts.mkdir(parents=True, exist_ok=True)
    for old in parts.glob("part-*"):  # from an earlier plan; one the game crashes in would pass for new
        old.unlink()
    spec = film.job(made, line, account, f"/demos/{match}.dem", f"/output/short-{match}")
    out.write_text(json.dumps(spec, indent=2), encoding="utf-8")


def finish(match: int) -> None:
    folder, made, _ = load(match)
    parts = [WORK / "output" / f"short-{match}" / f"part-{n}.mp4" for n in range(1, len(made["clips"]) + 1)]
    look(parts, folder)
    probe = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"]
    lengths = [float(subprocess.check_output([*probe, str(p)])) for p in parts]
    (folder / "captions.ass").write_text(film.captions(made, lengths), encoding="utf-8")
    (folder / "parts.txt").write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "parts.txt"]
        + ["-vf", f"{film.COLOURS},ass=captions.ass:fontsdir=/usr/share/fonts/shorts"]
        + ["-c:v", "libx264", "-crf", "18", *film.COLOUR_TAGS]
        + ["-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "short.part.mp4"],
        cwd=folder,
        check=True,
    )
    (folder / "short.part.mp4").rename(folder / "short.mp4")


def look(parts: list[Path], folder: Path) -> None:
    """Every frame of every clip against the ones before it, and a big picture of each for a person."""
    wrong = []
    for part in parts:
        pics = inspect.frames(str(part))
        old, hitches = inspect.faults(pics)
        inspect.sheet(str(part), inspect.worst(old or hitches, 24, len(pics)), str(folder / f"{part.stem}.png"))
        wrong += [f"{part.name}: {w}" for w in inspect.verdict(old, hitches, len(pics))]
    if wrong:
        sys.exit("The clips are broken, nothing was put together:\n  " + "\n  ".join(wrong))


def main() -> None:
    p = argparse.ArgumentParser(prog="shorts")
    p.add_argument("step", choices=["fetch", "ask", "answer", "job", "finish"])
    p.add_argument("match", type=int)
    p.add_argument("--salts")
    p.add_argument("--hint", default="")
    p.add_argument("--account", type=int, default=int(os.environ.get("SHORT_ACCOUNT") or 0))
    a = p.parse_args()
    if a.step in ("ask", "job") and not a.account:
        sys.exit("whose short? set SHORT_ACCOUNT to the player's account id")
    try:
        if a.step == "fetch":
            fetch(a.match, a.salts)
        elif a.step == "ask":
            ask(a.match, a.account, a.hint)
        elif a.step == "answer":
            sys.exit(answer(a.match, a.hint))
        elif a.step == "job":
            job(a.match, a.account)
        else:
            finish(a.match)
    except (LookupError, urllib.error.URLError) as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()

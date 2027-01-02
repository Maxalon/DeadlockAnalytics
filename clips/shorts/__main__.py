"""The steps of `clips/short`, run inside its container (see clips/README.md):

fetch <match> [--salts JSON]     the replay, into /work/demos
ask <match> [--hint TEXT]        the timeline and the question for Claude, into /work/shorts/<match>
answer <match> [--hint TEXT]     checks the answer: the plan, or exit code 3 and a new question
job <match>                      the renderer's job for what isn't filmed yet
sound <match>                    the renderer's job for the sound that isn't recorded yet
finish <match>                   the rendered clips with captions, chat and sound, as short.mp4
"""

from __future__ import annotations

import argparse
import bz2
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import chat, check, director, film, inspect, mend, sound
from .timeline import Timeline, read

WORK = Path(os.environ.get("CLIPS_DIR", "/work"))
API = "https://api.deadlock-api.com/v1"
FONTS = [Path("/usr/share/fonts/shorts/barlow-700.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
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


def footage(match: int) -> Path:
    """What was filmed of a match. A clip is `part-<n>.mp4` until it was looked at, then `<first tick>-<last
    tick>.mp4`: a plan that only cuts shorter or changes words needs nothing filmed again."""
    return WORK / "output" / f"short-{match}"


def sources(made: dict, line: Timeline, folder: Path) -> list[tuple[str, tuple[int, int]]]:
    """Per clip the footage it is in (or will be), and the ticks of the clip."""
    there = [p.stem for p in folder.glob("*-*.mp4")]
    spans = [film.ticks(clip, line) for clip in made["clips"]]
    return [(film.covering(there, span) or f"part-{n}", span) for n, span in enumerate(spans, 1)]


def job(match: int, account: int) -> None:
    """Writes the renderer's job for what isn't filmed yet; no file if that is nothing."""
    _, made, line = load(match)
    out = WORK / "jobs" / "short" / f"{match}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    folder = footage(match)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("part-*"):  # from an earlier plan; one the game crashes in would pass for new
        old.unlink()
    new = {name: span for name, span in sources(made, line, folder) if name.startswith("part-")}
    if new:
        spec = film.job(new, account, f"/demos/{match}.dem", f"/output/{folder.name}")
        out.write_text(json.dumps(spec, indent=2), encoding="utf-8")


def record(match: int, account: int) -> None:
    """Writes the renderer's job for the sound that isn't recorded yet; no file if that is nothing."""
    _, made, line = load(match)
    out = WORK / "jobs" / "short" / f"{match}.sound.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    folder = footage(match) / "sound"
    folder.mkdir(parents=True, exist_ok=True)
    if new := sound.missing([film.ticks(clip, line) for clip in made["clips"]], folder):
        spec = sound.job(new, account, f"/demos/{match}.dem", f"/output/{folder.parent.name}/{folder.name}")
        out.write_text(json.dumps(spec, indent=2), encoding="utf-8")


def finish(match: int) -> None:
    folder, made, line = load(match)
    filmed = footage(match)
    heard = sound.recorded(filmed / "sound")
    sounds = [(film.covering(heard, span), span) for span in (film.ticks(clip, line) for clip in made["clips"])]
    if not all(name for name, _ in sounds):
        sys.exit("some clips have no sound, nothing was put together")
    clips = sources(made, line, filmed)
    new = {name: span for name, span in clips if name.startswith("part-")}
    look([filmed / f"{name}.mp4" for name in new], folder)
    for name, (a, b) in new.items():
        (filmed / f"{name}.mp4").rename(filmed / f"{a}-{b}.mp4")
    shown = [(filmed / f"{name}.mp4", span) for name, span in sources(made, line, filmed)]
    put_together(shown, sounds, made, line, folder)


def put_together(
    clips: list[tuple[Path, tuple[int, int]]],
    sounds: list[tuple[str, tuple[int, int]]],
    made: dict,
    line: Timeline,
    folder: Path,
) -> None:
    """The cut, the captions, the chat and the sound."""
    rate = mend.rate(clips[0][0])
    inputs, cuts, lengths = [], [], []
    for n, (path, (a, b)) in enumerate(clips):
        first, last = (int(x) for x in path.stem.split("-"))
        per_tick = max(1, round(len(inspect.frames(str(path))) / (last - first)))  # filmed at 64 or 128 a second
        inputs += ["-i", str(path)]
        cut = f"start_frame={(a - first) * per_tick}:end_frame={(b - first) * per_tick}"
        cuts.append(f"[{n}:v]trim={cut},setpts=PTS-STARTPTS[v{n}]")
        lengths.append((b - a) * per_tick / rate)
    total = sum(lengths) + check.HOLD_S
    (folder / "captions.ass").write_text(film.captions(made, lengths), encoding="utf-8")
    sound.lay(sounds, lengths, total, clips[0][0].parent / "sound", folder / "sound.wav")
    messages = chat.feed(film.messages(made, line, lengths), total)
    painter = chat.Painter(messages, portraits({m.hero for m in messages}), FONTS)
    hold = f"tpad=stop_mode=clone:stop_duration={check.HOLD_S}"
    joined = "".join(f"[v{n}]" for n in range(len(clips))) + f"concat=n={len(clips)},{hold}[all]"
    over = f"[{len(clips)}:v]scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[chat]"
    final = f"[all]{film.COLOURS},ass=captions.ass:fontsdir={FONTS[0].parent}[told]"
    graph = ";".join([*cuts, joined, over, final, f"[told][chat]overlay=0:{film.CHAT_Y}:format=yuv420[out]"])
    strip = ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{chat.WIDTH}x{chat.HEIGHT}", "-r", str(rate), "-i", "-"]
    encoder = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", *inputs, *strip, "-i", "sound.wav"]
        + ["-filter_complex", graph, "-map", "[out]", "-map", f"{len(clips) + 1}:a", "-c:a", "aac", "-b:a", "192k"]
        + ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"]
        + ["-movflags", "+faststart", "short.part.mp4"],
        cwd=folder,
        stdin=subprocess.PIPE,
    )
    with encoder:
        for i in range(round(total * rate)):
            encoder.stdin.write(painter.frame(i / rate))
    if encoder.returncode:
        sys.exit("ffmpeg could not put the short together")
    (folder / "short.part.mp4").rename(folder / "short.mp4")


def portraits(heroes: set[str]) -> dict[str, Path]:
    """The heroes' faces as in the game's chat, kept after the first time."""
    folder = WORK / "shorts" / "heroes"
    folder.mkdir(parents=True, exist_ok=True)
    out = {h: folder / f"{re.sub(r'[^A-Za-z0-9]', '_', h)}.png" for h in heroes}
    if any(not p.exists() for p in out.values()):
        images = {h["name"]: h["images"] for h in json.load(get(f"{API}/assets/heroes?language=english"))}
        for hero, path in out.items():
            if not path.exists():
                part = path.with_suffix(".part")
                part.write_bytes(get(images[hero]["icon_image_small"]).read())
                part.rename(path)
    return out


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
    p.add_argument("step", choices=["fetch", "ask", "answer", "job", "sound", "finish"])
    p.add_argument("match", type=int)
    p.add_argument("--salts")
    p.add_argument("--hint", default="")
    p.add_argument("--account", type=int, default=int(os.environ.get("SHORT_ACCOUNT") or 0))
    a = p.parse_args()
    if a.step in ("ask", "job", "sound") and not a.account:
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
        elif a.step == "sound":
            record(a.match, a.account)
        else:
            finish(a.match)
    except (LookupError, urllib.error.URLError) as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()

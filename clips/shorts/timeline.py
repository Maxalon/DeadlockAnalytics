"""A replay as a short text: what happened, when, to whom.

`read(demo_path, names, me, leavers)` -> `Timeline`: events with an id each (`E12`), sorted by time.
`Timeline.text()` is what Claude reads; `clips/shorts/check.py` holds its answer against the same
events. Times are the match clock in seconds; `tick` is the same moment in the replay.

Players appear by hero name only, never by their Steam name or id; the player the short is about
is "YOU". Chat is the one thing in here that somebody else wrote: see director.py.

The camera of a short follows YOU, so an event also says whether it happened near enough to be
in the picture (`near`), and the timeline knows when YOU were dead and when the game was paused.
"""

from __future__ import annotations

import json
import math
import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import asdict, dataclass, field

UNITS_PER_METRE = 39.37  # Source 2 measures in inches
MULTI_KILL_GAP_S = 15.0  # like the game: each kill within this long of the one before
MULTI = {2: "DOUBLE KILL", 3: "TRIPLE KILL", 4: "QUADRA KILL", 5: "PENTA KILL", 6: "TEAM WIPE"}

# Enemies keeping each other company: closer than NEAR, neither hurting the other, for at least
# TOGETHER_S; a break of up to BREAK_S (a pillar, a dash) doesn't end it.
NEAR_M = 9.0
TOGETHER_S = 6.0
BREAK_S = 1.5
SAMPLE_S = 0.5
PEACE_S = 4.0  # no damage between the two within this long of a moment

IN_PICTURE_M = 40.0

# YOU standing about, which makes a dull picture: slower than this, for at least this long.
STILL_M_PER_S = 0.7
STILL_S = 2.0

SAID = re.compile(r"(YOU|.+? \((ally|enemy)\)) wrote «(.*)»", re.S)


@dataclass(frozen=True)
class Event:
    id: str
    tick: int
    t: float
    kind: str
    text: str
    heroes: tuple[str, ...] = ()
    end: float | None = None  # events that last
    near: bool = True

    def line(self) -> str:
        when = clock(self.t) + (f"-{clock(self.end)}" if self.end else "")
        return f"{self.id} {when} {self.kind}: {self.text}{'' if self.near else ' [far]'}"

    def said(self) -> tuple[str, str, str] | None:
        """(hero, "YOU" / "ally" / "enemy", text) of a chat message."""
        m = SAID.fullmatch(self.text) if self.kind == "ALL-CHAT" else None
        return (self.heroes[0], m[2] or "YOU", m[3]) if m else None


@dataclass
class Timeline:
    match_id: int
    me: str
    duration: float
    won: bool | None
    teams: dict[str, list[str]]
    events: list[Event]
    tick_rate: int = 64
    clock_ticks: list[tuple[float, int]] = field(default_factory=list)  # (seconds, tick), ascending
    dead: list[tuple[float, float]] = field(default_factory=list)  # when YOU were
    pauses: list[float] = field(default_factory=list)  # the clock stands still at these
    still: list[tuple[float, float]] = field(default_factory=list)  # when YOU stood about

    def save(self, path) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False)

    @classmethod
    def load(cls, path) -> Timeline:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        raw["events"] = [Event(**{**e, "heroes": tuple(e["heroes"])}) for e in raw["events"]]
        for key in ("clock_ticks", "dead", "still"):
            raw[key] = [tuple(x) for x in raw.get(key, [])]
        return cls(**raw)

    def tick_at(self, t: float) -> int:
        """The replay's tick at a time of the match clock (pauses don't count on the clock)."""
        i = max(0, bisect_right(self.clock_ticks, (t, 1 << 60)) - 1)
        base, tick = self.clock_ticks[i]
        return round(tick + (t - base) * self.tick_rate)

    def text(self) -> str:
        result = {True: "won", False: "lost", None: "result unknown"}[self.won]
        return "\n".join(
            [
                f"Match length {clock(self.duration)}, {result}. YOU play {self.me}.",
                f"Your team: {', '.join(self.teams['mine'])}",
                f"Enemies: {', '.join(self.teams['theirs'])}",
                f"YOU were dead: {', '.join(f'{clock(a)}-{clock(b)}' for a, b in self.dead) or 'never'}",
                f"YOU stood still: {', '.join(f'{clock(a)}-{clock(b)}' for a, b in self.still) or 'never'}",
                f"The game was paused at: {', '.join(clock(t) for t in self.pauses) or 'never'}",
                "",
                *(e.line() for e in self.events),
            ]
        )


def clock(t: float) -> str:
    s = max(0, math.floor(t * 10 + 0.5) / 10)
    return f"{int(s // 60):02d}:{s % 60:04.1f}"


def spans(times: list[float], step: float, gap: float, least: float) -> list[tuple[float, float]]:
    """Stretches of a sorted list of sample times, bridging breaks of up to `gap`."""
    out: list[tuple[float, float]] = []
    start = last = None
    for t in times:
        if last is None or t - last > gap + step:
            if last is not None and last - start >= least:
                out.append((start, last))
            start = t
        last = t
    if last is not None and last - start >= least:
        out.append((start, last))
    return out


def standing(where: dict[float, tuple[float, float, float]]) -> list[tuple[float, float]]:
    """When a hero hardly moved, from their places by sample time."""
    slow = STILL_M_PER_S * SAMPLE_S * UNITS_PER_METRE
    return spans(
        [t for t, p in sorted(where.items()) if (q := where.get(t + SAMPLE_S)) and math.dist(p, q) < slow],
        SAMPLE_S,
        0,
        STILL_S,
    )


def multi_kills(kills: list[tuple[float, str, str]]) -> list[tuple[float, float, str, list[str]]]:
    """(first, last, killer, victims) for every run of two or more kills by one hero."""
    out, runs = [], {}
    for t, killer, victim in sorted(kills):
        run = runs.get(killer)
        if run and t - run[1] <= MULTI_KILL_GAP_S:
            run[1] = t
            run[3].append(victim)
        else:
            runs[killer] = run = [t, t, killer, [victim]]
            out.append(run)
    return [tuple(r) for r in out if len(r[3]) > 1]


def company(
    positions: dict[str, dict[float, tuple[float, float, float]]],
    enemies: list[tuple[str, str]],
    damage: dict[frozenset, list[float]],
    near_m: float = NEAR_M,
) -> list[tuple[float, float, str, str, float, float]]:
    """Enemies staying close without hurting each other: (start, end, a, b, metres apart on
    average, metres they walked). `positions` holds living heroes only, by sample time."""
    out = []
    for a, b in enemies:
        hits = damage.get(frozenset((a, b)), [])
        times = []
        for t, p in positions[a].items():
            q = positions[b].get(t)
            if q is None or math.dist(p, q) > near_m * UNITS_PER_METRE:
                continue
            i = bisect_right(hits, t - PEACE_S)
            if i < len(hits) and hits[i] <= t + PEACE_S:
                continue
            times.append(t)
        for start, end in spans(sorted(times), SAMPLE_S, BREAK_S, TOGETHER_S):
            inside = [t for t in sorted(times) if start <= t <= end]
            apart = sum(math.dist(positions[a][t], positions[b][t]) for t in inside) / len(inside)
            path = [positions[a][t] for t in inside]
            walked = sum(math.dist(p, q) for p, q in zip(path, path[1:], strict=False))
            out.append((start, end, a, b, apart / UNITS_PER_METRE, walked / UNITS_PER_METRE))
    return out


def read(demo_path: str, names: dict, me: int, leavers: dict[int, float] | None = None) -> Timeline:
    """The timeline of a replay. `names`: {"heroes": {id: name}, "ultimates": {id: name},
    "abilities": {id: name}}; `me`: account id; `leavers`: {hero id: second they left}."""
    from boon import Demo  # only needed to read a replay, not to test the rest

    demo = Demo(demo_path, preload=False)
    players = demo.players.to_dicts()
    mine = next((p for p in players if p["steam_id"] - 76561197960265728 == me), None)
    if mine is None:
        raise LookupError(f"account {me} did not play in this match")
    hero = {p["hero_id"]: names["heroes"].get(p["hero_id"], f"hero {p['hero_id']}") for p in players}
    team = {p["hero_id"]: p["team_num"] for p in players}
    my_id, my_team = mine["hero_id"], mine["team_num"]

    def who(h: int) -> str:
        if h == my_id:
            return "YOU"
        return f"{hero[h]} ({'ally' if team[h] == my_team else 'enemy'})" if h in hero else "someone"

    def side(t: int) -> str:
        return {my_team: "your team"}.get(t, "the enemies" if t in (2, 3) else "nobody")

    # The clock against the ticks, once a second, so that a paused match still lines up.
    rate = demo.tick_rate
    last_tick = min(demo.game_over_tick or demo.total_ticks, demo.total_ticks)
    marks: list[tuple[float, int]] = []
    pauses: list[float] = []
    for tick in range(demo.game_start_tick or 0, last_tick, rate):
        t = demo.tick_to_match_seconds(tick)
        if not marks or t > marks[-1][0]:
            marks.append((t, tick))
        elif round(t, 1) not in pauses:
            pauses.append(round(t, 1))
    at = demo.tick_to_match_seconds
    found: list[tuple[int, float, str, str, tuple[int, ...], float | None, tuple | None]] = []

    def add(tick, kind, text, heroes=(), end=None, pos=None):
        found.append((tick, at(tick), kind, text, tuple(heroes), end, pos))

    kills = demo.kills.to_dicts()
    ticks_of = defaultdict(list)
    for k in kills:
        a, v = k["attacker_hero_id"], k["victim_hero_id"]
        helped = [who(h) for h in k["assister_hero_ids"] or [] if h in hero]
        by = who(a) if a in hero else "the map (no player)"
        note = f", with {', '.join(helped)}" if helped else ", alone" if a in hero else ""
        add(k["tick"], "KILL", f"{by} killed {who(v)}{note}", (a, v, *(k["assister_hero_ids"] or [])))
        if a in hero:
            ticks_of[a].append((at(k["tick"]), a, v, k["tick"]))
    for start, end, a, victims in multi_kills([(t, a, v) for r in ticks_of.values() for t, a, v, _ in r]):
        tick = next(k for t, _, _, k in ticks_of[a] if t == start)
        label = MULTI.get(len(victims), f"{len(victims)} KILLS")
        add(tick, "MULTI", f"{label} by {who(a)}: {', '.join(who(v) for v in victims)}", (a, *victims), end)

    for p in demo.parries.to_dicts():
        d, a = p["defender_hero_id"], p["attacker_hero_id"]
        what = names["abilities"].get(p["attacker_ability_id"]) or "melee"
        add(p["tick"], "PARRY", f"{who(d)} parried {who(a)} ({what})", (d, a))

    for u in demo.ability_usages.to_dicts():
        if u["ability_id"] in names["ultimates"] and u["hero_id"] in hero:
            add(u["tick"], "ULT", f"{who(u['hero_id'])} used {names['ultimates'][u['ability_id']]}", (u["hero_id"],))

    for c in demo.chat.to_dicts():
        if c["chat_type"] == "all" and c["hero_id"] in hero:
            text = " ".join(c["text"].split())[:200]
            add(c["tick"], "ALL-CHAT", f"{who(c['hero_id'])} wrote «{text}»", (c["hero_id"],))

    for h, t in (leavers or {}).items():
        if h in hero:
            tick = marks[max(0, bisect_right(marks, (t, 1 << 60)) - 1)][1]
            add(tick, "LEFT", f"{who(h)} left the match", (h,))

    _objectives(demo, add, side)

    # Where everybody was, and who hurt whom.
    ticks = [tick for _, tick in marks]
    half = [t + rate // 2 for t in ticks]
    seen = demo.snapshots("player_ticks", ticks=sorted({*ticks, *(h for h in half if h < last_tick)}))
    rows = seen.select("tick", "hero_id", "x", "y", "z", "is_alive", "in_regen_zone").to_dicts()
    where: dict[int, dict[float, tuple]] = defaultdict(dict)  # without the bases' safe zones
    everywhere: dict[int, dict[float, tuple]] = defaultdict(dict)
    alive: dict[int, set[float]] = defaultdict(set)
    for r in rows:
        if r["is_alive"]:
            alive[r["hero_id"]].add(round(at(r["tick"]) * 2) / 2)
            everywhere[r["hero_id"]][round(at(r["tick"]) * 2) / 2] = (r["x"], r["y"], r["z"])
        if r["is_alive"] and not r["in_regen_zone"]:
            where[r["hero_id"]][round(at(r["tick"]) * 2) / 2] = (r["x"], r["y"], r["z"])
    hurt: dict[frozenset, list[float]] = defaultdict(list)
    for tick, a, v, amount in demo.damage.select("tick", "attacker_hero_id", "victim_hero_id", "damage").iter_rows():
        if amount and a in hero and v in hero and a != v:
            hurt[frozenset((a, v))].append(at(tick))
    for hits in hurt.values():
        hits.sort()
    pairs = [(a, b) for a in hero for b in hero if team[a] == my_team and team[b] != my_team]
    for start, end, a, b, apart, walked in company(where, pairs, hurt):
        if my_id not in (a, b) and end - start < 2 * TOGETHER_S:
            continue  # of other people only the remarkable ones
        tick = marks[max(0, bisect_right(marks, (start, 1 << 60)) - 1)][1]
        pace = walked / max(1, end - start)
        text = (
            f"{who(a)} and {who(b)} stayed {apart:.0f} m apart for {end - start:.0f} s "
            f"without hurting each other, {'moving' if pace > 2 else 'standing about'} ({walked:.0f} m)"
        )
        found.append((tick, start, "PEACE", text, (a, b), end, None))

    def place(h: int, t: float) -> tuple | None:
        """Where a hero was: the victim of a kill no longer stands anywhere at that moment."""
        base = round(t * 2) / 2
        return next((p for back in range(5) if (p := everywhere[h].get(base - back * SAMPLE_S))), None)

    def near(kind, t, heroes, pos) -> bool:
        if kind == "ALL-CHAT" or my_id in heroes:
            return True
        here = place(my_id, t)
        spots = [pos] if pos else [p for h in heroes if (p := place(h, t))]
        return bool(here) and any(math.dist(here, p) <= IN_PICTURE_M * UNITS_PER_METRE for p in spots)

    sampled = sorted({round(at(r["tick"]) * 2) / 2 for r in rows})
    found.sort(key=lambda f: (f[1], f[0]))
    events = [
        Event(
            f"E{i}",
            tick,
            round(t, 2),
            kind,
            text,
            tuple(hero[h] for h in heroes if h in hero),
            end,
            near(kind, t, heroes, pos),
        )
        for i, (tick, t, kind, text, heroes, end, pos) in enumerate(found, 1)
    ]
    winner = demo.winning_team_num
    return Timeline(
        match_id=demo.match_id,
        me=hero[my_id],
        duration=marks[-1][0],
        won=None if winner not in (2, 3) else winner == my_team,
        teams={
            "mine": [hero[h] for h in hero if team[h] == my_team],
            "theirs": [hero[h] for h in hero if team[h] != my_team],
        },
        events=events,
        tick_rate=rate,
        clock_ticks=marks,
        dead=spans([t for t in sampled if t not in alive[my_id]], SAMPLE_S, 0, 1),
        pauses=pauses,
        still=standing(everywhere[my_id]),
    )


def _objectives(demo, add, side) -> None:
    """Buildings that fell, the mid boss, the urn's deliveries."""
    label = {"patron": "Patron", "barracks": "Base Guardian", "titan": "Walker", "walker": "Walker"}
    down = set()
    for o in demo.objectives.sort("tick").to_dicts():
        if o["objective_type"] == "mid_boss":
            continue  # has a list of its own, below
        key = (o["entity_id"], o["entity_serial"], o["phase"])
        if o["health"] <= 0 and o["max_health"] > 0 and key not in down:
            down.add(key)
            name = label.get(o["objective_type"], o["objective_type"].replace("_", " ").title())
            add(o["tick"], "OBJECTIVE", f"{name} of {side(o['team_num'])} fell", pos=(o["x"], o["y"], o["z"]))
    for m in demo.mid_boss.to_dicts():
        if m["event"] == "killed":
            add(m["tick"], "OBJECTIVE", "the Mid Boss was killed")
        elif m["event"] == "picked_up":
            add(m["tick"], "OBJECTIVE", f"{side(m['team_num'])} took the Rejuvenator")

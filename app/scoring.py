"""Reconstruction of Valve's MVP score. See research/mvp-115701682/REPORT.md.

score = sum over stats of  weight * (value - hero_mean) / hero_sd

- Values are raw match totals (no per-minute scaling; Valve's own debug log printed the
  raw integer value, and duration-normalised variants fit the observed ranks worse).
- Means and SDs are per hero, from recent ranked+unranked Normal-mode matches.
- Weights were fitted on 26k matches (95.5% exact-MVP accuracy); Valve's own constants
  are not public, so treat them as estimates.
- Rank 1 goes to the best score on the winning team; ranks 2-3 to the next two scores
  from either team, with at least one player from the losing team always in the top 3.

The length-adjusted score is ours, not Valve's: the same sum, with each stat compared to
games of the same length on the hero (`at_length`). Valve's score grows with game length for
everyone in the match, so only the adjusted one compares a player's matches with each other.
"""

from dataclasses import dataclass

# Valve tracked-stat name -> (match_players column(s), weight)
STATS: dict[str, tuple[tuple[str, ...], float]] = {
    "kills": (("kills",), 1.0),
    "assists": (("assists",), 1.0),
    "deaths": (("deaths",), -0.5),
    "net_worth": (("net_worth",), 0.2),
    # Valve's stat 54 is the expression player_damage + ally_healing; self-healing is not counted.
    "player_damage_and_ally_healing": (("player_damage", "ally_healing"), 1.0),
    "objective_damage": (("objective_damage",), 0.5),
}

LABELS = {
    "kills": "Kills",
    "assists": "Assists",
    "deaths": "Deaths",
    "net_worth": "Souls",
    "player_damage_and_ally_healing": "Player damage + ally healing",
    "objective_damage": "Objective damage",
}

# For table headers and narrow screens.
SHORT_LABELS = {
    "kills": "K",
    "assists": "A",
    "deaths": "D",
    "net_worth": "Souls",
    "player_damage_and_ally_healing": "Dmg",
    "objective_damage": "Obj",
}


def stat_value(player, stat: str) -> float | None:
    """None when the stat isn't known yet (a match stored from the history only)."""
    columns, _ = STATS[stat]
    values = [player[c] for c in columns]
    return None if any(v is None for v in values) else float(sum(values))


@dataclass
class Component:
    stat: str
    value: float | None
    mean: float | None
    sd: float | None
    weight: float

    @property
    def z(self) -> float | None:
        if self.value is None or self.mean is None or not self.sd:
            return None
        return (self.value - self.mean) / self.sd

    @property
    def contribution(self) -> float:
        z = self.z
        return 0.0 if z is None else self.weight * z

    @property
    def label(self) -> str:
        return LABELS[self.stat]

    @property
    def short(self) -> str:
        return SHORT_LABELS[self.stat]


def components(player, baselines: dict[tuple[int, str], tuple[float, float]]) -> list[Component]:
    """baselines maps (hero_id, stat) -> (mean, sd)."""
    out = []
    for stat, (_, weight) in STATS.items():
        mean, sd = baselines.get((player["hero_id"], stat), (None, None))
        out.append(Component(stat, stat_value(player, stat), mean, sd, weight))
    return out


# (duration_s, mean, sd) per length bucket of one hero and stat, shortest first: the bucket's
# average game length and the stat's mean and SD in it.
Curve = list[tuple[float, float, float]]


def _interpolate(curve: Curve, duration_s: float) -> tuple[float, float]:
    """Mean and SD at a game length: a straight line between the buckets around it. Past the
    first or last bucket the line of the outer two carries on, since the shortest and longest
    games are far from their bucket's average."""
    if len(curve) == 1:
        return curve[0][1], curve[0][2]
    hi = next((i for i, node in enumerate(curve) if node[0] >= duration_s), len(curve) - 1)
    hi = max(hi, 1)
    (t0, m0, s0), (t1, m1, s1) = curve[hi - 1], curve[hi]
    f = (duration_s - t0) / (t1 - t0) if t1 > t0 else 0.0
    mean, sd = m0 + f * (m1 - m0), s0 + f * (s1 - s0)
    if not 0 <= f <= 1:  # extrapolated: a mean can't go below zero, an SD not collapse
        nearest = s0 if f < 0 else s1
        mean, sd = max(mean, 0.0), max(sd, nearest / 2)
    return mean, sd


def at_length(curves: dict[tuple[int, str], Curve], duration_s: float) -> dict[tuple[int, str], tuple[float, float]]:
    """Baselines for games of one length, shaped like the plain ones: (hero_id, stat) -> (mean, sd)."""
    return {key: _interpolate(curve, duration_s) for key, curve in curves.items() if curve}


def score(player, baselines) -> float | None:
    comps = components(player, baselines)
    if any(c.z is None for c in comps):
        return None  # hero missing from the baseline snapshot (e.g. a brand-new hero)
    return sum(c.contribution for c in comps)


def predict_ranks(players: list[dict], scores: dict[int, float | None], winning_team: int) -> dict[int, int]:
    """Apply Valve's selection rule to scores keyed by player_slot. Returns slot -> rank (1-3)."""
    scored = [p for p in players if scores.get(p["player_slot"]) is not None]
    by_score = sorted(scored, key=lambda p: scores[p["player_slot"]], reverse=True)
    winners = [p for p in by_score if p["team"] == winning_team]
    losers = [p for p in by_score if p["team"] != winning_team]
    if not winners or not losers:
        return {}
    first = winners[0]
    rest = [p for p in by_score if p is not first]
    second = rest[0]
    if second["team"] != winning_team or rest[1]["team"] != winning_team:
        third = rest[1]
    else:
        third = losers[0]  # top three would all be winners: the best loser takes rank 3
    return {first["player_slot"]: 1, second["player_slot"]: 2, third["player_slot"]: 3}

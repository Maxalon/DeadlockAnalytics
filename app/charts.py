"""Inline SVG charts rendered server-side. They work without JavaScript; static/chart.js only
adds the details box."""

from datetime import UTC, datetime

from markupsafe import Markup, escape

W, H, PAD = 720, 200, 28


def _signed(v) -> str:
    return "" if v is None else f"{v:+.2f}"


def _match_details(m: dict, hero: str, average: float | None = None) -> dict[str, str]:
    """What the details box shows for one match; also the native tooltip and the link's label."""
    rank = {1: "MVP", 2: "Key Player", 3: "Key Player"}.get(m.get("mvp_rank"), "")
    mvp_score = None if m.get("mvp_gap") is None else m["score"] - m["mvp_gap"]
    adjusted = m.get("adjusted")
    return {
        "date": datetime.fromtimestamp(m["start_time"], UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "hero": hero,
        "result": ("Win" if m.get("won") else "Loss") + (" · not scored" if m.get("not_scored") else ""),
        "kda": f"{m['kills']} / {m['deaths']} / {m['assists']}",
        "length": "" if m.get("duration_s") is None else f"{m['duration_s'] // 60}:{m['duration_s'] % 60:02d}",
        "score": _signed(m["score"]),
        "mvp": _signed(mvp_score),
        "gap": _signed(m.get("mvp_gap")),
        "adjusted": _signed(adjusted),
        "avg": _signed(average),
        "vsavg": "" if adjusted is None or average is None else _signed(adjusted - average),
        "rank": rank,
    }


def score_trend(matches: list[dict], hero_names: dict[int, str] | None = None) -> Markup | None:
    """Score per match (oldest → newest) against the MVP score of that match."""
    return _trend(
        [m for m in matches if m.get("score") is not None],
        hero_names or {},
        kind="score",
        value=lambda m: m["score"],
        reference=lambda m: None if m.get("mvp_gap") is None else m["score"] - m["mvp_gap"],
        label="Score per match, oldest to newest",
    )


def adjusted_trend(
    matches: list[dict], hero_names: dict[int, str] | None = None, average: float | None = None
) -> Markup | None:
    """Score for the game's length per match (oldest → newest) against the player's own average."""
    return _trend(
        [m for m in matches if m.get("adjusted") is not None],
        hero_names or {},
        kind="adjusted",
        value=lambda m: m["adjusted"],
        reference=lambda m: average,
        label="Score for the game's length per match, oldest to newest",
        average=average,
    )


def _trend(pts: list[dict], hero_names: dict[int, str], kind, value, reference, label, average=None) -> Markup | None:
    """A line of one value per match with a dashed reference line. Dots: filled = MVP, ringed =
    Key Player. Every match is a full-height link column that shows the match's details
    (static/chart.js: on hover, or on a tap, where a second tap opens the match; the native
    tooltip and a plain link without JavaScript)."""
    if len(pts) < 2:
        return None
    refs = [reference(m) for m in pts]
    values = [value(m) for m in pts] + [r for r in refs if r is not None]
    lo, hi = min(min(values), 0.0), max(max(values), 0.0)
    span = (hi - lo) or 1.0
    step = (W - 2 * PAD) / (len(pts) - 1)

    def x(i):
        return PAD + i * step

    def y(v):
        return H - PAD - (v - lo) * (H - 2 * PAD) / span

    you = " ".join(f"{x(i):.1f},{y(value(m)):.1f}" for i, m in enumerate(pts))
    ref = " ".join(f"{x(i):.1f},{y(r):.1f}" for i, r in enumerate(refs) if r is not None)
    dots, hits = [], []
    for i, m in enumerate(pts):
        cls, r = "dot", 2.5
        if m.get("mvp_rank") == 1:
            cls, r = "dot mvp", 4.5
        elif m.get("mvp_rank") in (2, 3):
            cls, r = "dot key", 4.5
        cx, cy = f"{x(i):.1f}", f"{y(value(m)):.1f}"
        dots.append(f'<circle class="{cls}" cx="{cx}" cy="{cy}" r="{r}"/>')

        d = _match_details(m, hero_names.get(m["hero_id"], f"hero {m['hero_id']}"), average)
        summary = f"{d['date']} · {d['hero']} · {d['result']} · {d['kda']} · "
        if kind == "adjusted":
            summary += f"score for its length {d['adjusted']}" + (
                f" · {d['vsavg']} to your average" if d["vsavg"] else ""
            )
        else:
            summary += f"score {d['score']}" + (f" · MVP score {d['mvp']}" if d["mvp"] else "")
        summary += f" · {d['rank']}" if d["rank"] else ""
        data = " ".join(f'data-{k}="{escape(v)}"' for k, v in d.items())
        # The column reaches halfway to each neighbour, so the pointer never has to hit the dot.
        left = max(x(i) - step / 2, 0)
        width = min(x(i) + step / 2, W) - left
        hits.append(
            f'<a class="hit" href="/matches/{m["match_id"]}" aria-label="{escape(summary)}" '
            f'data-x="{cx}" data-y="{cy}" {data}>'
            f"<title>{escape(summary)}</title>"
            f'<rect x="{left:.1f}" y="0" width="{width:.1f}" height="{H}"/></a>'
        )
    return Markup(
        f'<div class="chart-wrap" data-kind="{kind}">'
        f'<svg class="chart" viewBox="0 0 {W} {H}" role="group" aria-label="{label}">'
        f'<line class="zero" x1="{PAD}" x2="{W - PAD}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>'
        f'<text class="axis" x="{PAD - 6}" y="{y(0) + 4:.1f}" text-anchor="end">0</text>'
        f'<line class="crosshair" x1="0" x2="0" y1="{PAD / 2}" y2="{H - PAD / 2}"/>'
        f'<polyline class="line ref-line" points="{ref}"/>'
        f'<polyline class="line you" points="{you}"/>'
        + "".join(dots)
        + '<circle class="focus-ring" r="7" cx="-20" cy="-20"/>'
        + "".join(hits)
        + '</svg><div class="chart-tip" role="status" hidden></div></div>'
    )

"""Hero builds in the game's own format (`CMsgHeroBuild.details`), shared by the build browser,
the build editor and publishing through the bot.

    details = {
      "mod_categories": [{"name", "description", "optional", "width", "height",
                          "mods": [{"ability_id", "annotation", "sell_priority",
                                    "imbue_target_ability_id", ...}]}],
      "ability_order": {"currency_changes": [{"ability_id", "currency_type", "delta"}]},
    }

In the ability order, currency_type 2 is an ability unlock and 1 is ability points: delta -1,
-2, -5 buy an ability's first, second and third upgrade.

`imbue_target_ability_id` is the game's "Imbue Target" for an imbue item: the hero ability the
shop suggests imbuing, and the one Quickbuy picks by itself.

`width` and `height` are the size of a category's box in the game's shop, in the game's layout
pixels; the game's own editor writes them when a category is dragged to a size or compacted.
Without a width a category shrinks to a single item, and without a height the item cards are
cut off under their icon, so every build sent to the game gets both (`for_game`).
"""

import math

UNLOCK, POINTS = 2, 1
TIER_COST = (1, 2, 5)  # ability points for T1, T2, T3
MAX_CATEGORIES = 20
MAX_MODS = 60
MAX_NAME = 64
MAX_DESCRIPTION = 2000
MAX_NOTE = 200
DEFAULT_CATEGORIES = ("Early game", "Mid game", "Late game", "Situational")
# The size of a category's box in the game's shop, from the game's stylesheets
# (citadel_shop_mod_view.css, citadel_shop_mods_build_category.css) and from what its "Compact"
# button writes into builds: 176x163 for two items, 258x163 for three, 340x283 for eight in two rows.
GAME_CARD = (82, 120)  # an item card, 76x114, with its 3px margin
GAME_FRAME = (12, 43)  # the box around the cards: border and padding; in height also the header
GAME_MAX_COLUMNS = 12  # cards side by side across the shop's build panel
GAME_MIN_WIDTH = 100
GAME_HEADER_LINE = 21  # one more line of text in a header
GAME_OPTIONAL_TAG = 68  # the "OPTIONAL" tag after the name
# Widths of the header's letters at the name's size (16px bold), fitted to headers measured in
# the game's shop (within 3px on each), and the slack that covers the fit: a header that wraps
# takes the height the cards need.
_NARROW, _LOWER, _UPPER, _WIDE_LOWER, _WIDE_UPPER, _FULL = 4.25, 9.0, 10.25, 13.0, 13.25, 16.0
_HEADER_SLACK = 6
_DESCRIPTION_SCALE = 0.9  # the description is set at 15px semi-bold


def details_of(build: dict) -> dict:
    """The details of a build as deadlock-api returns it ({"hero_build": {...}}) or as stored."""
    hb = build.get("hero_build", build)
    return hb.get("details") or {}


def categories(details: dict) -> list[dict]:
    return [
        {
            "name": c.get("name") or "",
            "description": c.get("description") or "",
            "optional": bool(c.get("optional")),
            "mods": [
                {
                    "id": m.get("ability_id"),
                    "note": m.get("annotation") or "",
                    "sell_priority": m.get("sell_priority"),
                    "imbue": m.get("imbue_target_ability_id"),
                }
                for m in c.get("mods") or []
            ],
        }
        for c in details.get("mod_categories") or []
    ]


def ability_steps(details: dict, abilities: list[dict]) -> list[dict]:
    """The ability order as steps: {ability, unlock: bool, tier: 1-3}, skipping unknown abilities."""
    by_id = {a["id"]: a for a in abilities}
    tiers: dict[int, int] = {}
    steps = []
    for ch in (details.get("ability_order") or {}).get("currency_changes") or []:
        a = by_id.get(ch.get("ability_id"))
        if not a:
            continue
        if ch.get("currency_type") == UNLOCK:
            steps.append({"ability": a, "unlock": True, "tier": 0})
        elif ch.get("currency_type") == POINTS:
            tiers[a["id"]] = tiers.get(a["id"], 0) + 1
            steps.append({"ability": a, "unlock": False, "tier": tiers[a["id"]]})
    return steps


def valid_ability_order(changes: list[dict], ability_ids: set[int]) -> list[dict]:
    """The longest valid prefix of an ability order: unlock before upgrading, upgrades in order
    (1, 2, 5 points), at most 4 unlocks and 3 upgrades per ability."""
    unlocked: set[int] = set()
    tiers: dict[int, int] = {}
    out = []
    for ch in changes or []:
        aid, kind, delta = ch.get("ability_id"), ch.get("currency_type"), ch.get("delta")
        if aid not in ability_ids:
            break
        if kind == UNLOCK and delta == -1 and aid not in unlocked and len(unlocked) < 4:
            unlocked.add(aid)
        elif kind == POINTS and aid in unlocked and tiers.get(aid, 0) < 3 and delta == -TIER_COST[tiers.get(aid, 0)]:
            tiers[aid] = tiers.get(aid, 0) + 1
        else:
            break
        out.append({"ability_id": aid, "currency_type": kind, "delta": delta})
    return out


def _int(value, lo: int, hi: int) -> int | None:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def imbue_targets(items: list[dict], abilities: list[dict]) -> dict[int, set[int]]:
    """For each imbue item, the hero abilities it may be suggested for."""
    every = {a["id"] for a in abilities}
    not_ultimate = {a["id"] for a in abilities if not a.get("ultimate")}
    return {i["id"]: not_ultimate if i["imbue"] == "imbue_active_non_ult" else every for i in items if i.get("imbue")}


def clean_details(
    details: dict, item_ids: set[int], ability_ids: set[int], imbue: dict[int, set[int]] | None = None
) -> dict:
    """A build's details from the editor, reduced to what the game accepts: known items only,
    length limits, a valid ability order, imbue targets only on imbue items (`imbue`: the
    abilities each may take)."""
    cats = []
    for c in (details.get("mod_categories") or [])[:MAX_CATEGORIES]:
        mods = []
        for m in (c.get("mods") or [])[:MAX_MODS]:
            aid = _int(m.get("ability_id"), 1, 2**32 - 1)
            if aid not in item_ids:
                continue
            mod = {"ability_id": aid}
            note = str(m.get("annotation") or "").strip()[:MAX_NOTE]
            if note:
                mod["annotation"] = note
            prio = _int(m.get("sell_priority"), 1, 100)
            if prio:
                mod["sell_priority"] = prio
            target = _int(m.get("imbue_target_ability_id"), 1, 2**32 - 1)
            if target in (imbue or {}).get(aid, ()):
                mod["imbue_target_ability_id"] = target
            mods.append(mod)
        cats.append(
            {
                "name": str(c.get("name") or "").strip()[:MAX_NAME] or "Items",
                "description": str(c.get("description") or "").strip()[:MAX_DESCRIPTION],
                "optional": bool(c.get("optional")),
                "mods": mods,
            }
        )
    changes = valid_ability_order((details.get("ability_order") or {}).get("currency_changes") or [], ability_ids)
    return {"mod_categories": cats, "ability_order": {"currency_changes": changes}}


def _text_width(text: str) -> float:
    """About how wide the game draws a category name, in its layout pixels."""
    width = 0.0
    for ch in text:
        if ch in " iljtfrI.,:;!|'()[]/-":
            width += _NARROW
        elif ch in "mw":
            width += _WIDE_LOWER
        elif ch in "MW@%":
            width += _WIDE_UPPER
        elif ord(ch) >= 0x2E80:  # CJK and other full-width scripts
            width += _FULL
        elif ch.islower():
            width += _LOWER
        else:
            width += _UPPER
    return width


def game_size(category: dict) -> tuple[float, float]:
    """The width and height that show a category in the game's shop as its "Compact" button
    would: every item card in full and no room to spare. Up to twelve items stand in one row,
    more in rows of equal length. A box narrower than its header would wrap the header and push
    the cards out of sight, so it is as wide as its name, "optional" tag and description need;
    a header too long for the whole panel gets the height of its extra lines."""
    n = len(category.get("mods") or [])
    rows = math.ceil(n / GAME_MAX_COLUMNS)
    columns = math.ceil(n / rows) if rows else 0

    name = _text_width(str(category.get("name") or "")) + 16  # margins: 12 left, 4 right
    tag = GAME_OPTIONAL_TAG if category.get("optional") else 0
    description = _text_width(str(category.get("description") or "")) * _DESCRIPTION_SCALE
    header = name + tag + (description + 8 if description else 0) + _HEADER_SLACK
    border = 4
    columns = max(columns, min(GAME_MAX_COLUMNS, math.ceil((header + border - GAME_FRAME[0]) / GAME_CARD[0])))
    width = max(GAME_MIN_WIDTH, GAME_FRAME[0] + GAME_CARD[0] * columns)

    inside = width - border
    lines = 0
    if header > inside:  # the name keeps its line as far as it fits; the description wraps in the rest
        lines = math.ceil(name / inside) - 1
        room = inside - min(name, inside) - tag - 8
        if description and room >= 160:
            lines += math.ceil(description * 1.15 / room) - 1
        elif description:  # no room beside the name
            lines += math.ceil(description * 1.15 / (inside - 8))
    rows = math.ceil(n / columns) if n else 0
    return float(width), float(GAME_FRAME[1] + GAME_CARD[1] * rows + GAME_HEADER_LINE * lines)


def for_game(details: dict) -> dict:
    """The details as they go to the game: every category sized to its items (`game_size`), so
    the shop lays them out side by side, as builds made in the game are."""
    cats = []
    for c in details.get("mod_categories") or []:
        width, height = game_size(c)
        cats.append({**c, "width": width, "height": height})
    return {**details, "mod_categories": cats}


def from_item_list(items: list[int]) -> dict:
    """Saves from before the editor had categories: one category with the items in buy order."""
    return {
        "mod_categories": [
            {"name": "Items", "description": "", "optional": False, "mods": [{"ability_id": i} for i in items]}
        ],
        "ability_order": {"currency_changes": []},
    }


def empty() -> dict:
    return {
        "mod_categories": [
            {"name": n, "description": "", "optional": n == "Situational", "mods": []} for n in DEFAULT_CATEGORIES
        ],
        "ability_order": {"currency_changes": []},
    }


def all_item_ids(details: dict) -> list[int]:
    seen, out = set(), []
    for c in details.get("mod_categories") or []:
        for m in c.get("mods") or []:
            aid = m.get("ability_id")
            if aid not in seen:
                seen.add(aid)
                out.append(aid)
    return out

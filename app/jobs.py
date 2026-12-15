"""Background jobs: account match sync, hero baseline snapshots, hero/profile metadata."""

import hashlib
import json
import logging
import math
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime

from . import scoring
from .api import DeadlockApi
from .config import Settings
from .db import transaction
from .fetcher import Fetcher, FetcherError

log = logging.getLogger(__name__)

PAGE_SIZE = 1000
BASELINE_PAGE_SIZE = 5000
# Baselines by game length, for the length-adjusted score: this many buckets of equal size. A
# hero's bucket with fewer games than the minimum is left out and its neighbours stand in.
LENGTH_BUCKETS = 8
LENGTH_MIN_N = 30
LENGTH = "_length"  # the game length itself, kept next to the stats while accumulating
MAX_MINUTE = 120
# Matches can be ingested out of match-id order, so every sync re-checks this window.
SYNC_LOOKBACK_S = 2 * 86400
# Old matches can still show up long after they were played (e.g. once a player runs
# deadlock-api's ingest tool, which backfills their whole history), so once a day the sync
# re-reads the account's full history instead of only the lookback window.
FULL_RESYNC_S = 86400
TEAMS = {"Team0": 0, "Team1": 1}
NORMAL_GAME_MODE = 1  # Valve's ECitadelGameMode; the same matches deadlock-api's game_mode=normal returns


def _unix(value) -> int:
    if isinstance(value, int | float):
        return int(value)
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp())


def _flag(value) -> int | None:
    return None if value is None else int(value)


def _team(value) -> int:
    return TEAMS[value] if isinstance(value, str) else int(value)


def player_row(match_id: int, p: dict) -> dict:
    return {
        "match_id": match_id,
        "player_slot": p["player_slot"],
        "account_id": p["account_id"],
        "team": _team(p["team"]),
        "hero_id": p["hero_id"],
        "kills": p["kills"],
        "deaths": p["deaths"],
        "assists": p["assists"],
        "net_worth": p["net_worth"],
        "player_damage": p["max_player_damage"],
        "objective_damage": p["max_boss_damage"],
        "ally_healing": p["max_teammate_healing"],
        "mvp_rank": p.get("mvp_rank"),
        "abandon_time_s": p.get("abandon_match_time_s") or 0,
        "badge": p.get("badge") or None,
        "badge_source": "match" if p.get("badge") else None,
    }


def store_match(conn: sqlite3.Connection, m: dict) -> None:
    conn.execute(
        """INSERT INTO matches
             (match_id, start_time, duration_s, match_mode, game_mode, winning_team, average_badge, fetched_at,
              not_scored, average_badge_team0, average_badge_team1, low_pri_pool, new_player_pool, high_skill_parties)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(match_id) DO UPDATE SET start_time = excluded.start_time, duration_s = excluded.duration_s,
             match_mode = excluded.match_mode, game_mode = excluded.game_mode,
             winning_team = excluded.winning_team, average_badge = excluded.average_badge,
             fetched_at = excluded.fetched_at, not_scored = excluded.not_scored, detailed = 1,
             average_badge_team0 = excluded.average_badge_team0, average_badge_team1 = excluded.average_badge_team1,
             low_pri_pool = excluded.low_pri_pool, new_player_pool = excluded.new_player_pool,
             high_skill_parties = excluded.high_skill_parties,
             player_stats_at = NULL""",  # the player lines (with their stats) are replaced below
        (
            m["match_id"],
            _unix(m["start_time"]),
            m["duration_s"],
            m["match_mode"],
            m["game_mode"],
            _team(m["winning_team"]),
            m.get("average_badge"),
            int(time.time()),
            _flag(m.get("not_scored")),
            m.get("average_badge_team0") or None,
            m.get("average_badge_team1") or None,
            _flag(m.get("low_pri_pool")),
            _flag(m.get("new_player_pool")),
            _flag(m.get("is_high_skill_range_parties")),
        ),
    )
    # Ranks looked up while only the history line was stored (store_match replaces the lines).
    known = dict(
        conn.execute(
            "SELECT account_id, badge FROM match_players WHERE match_id = ? AND badge_source = 'current'",
            (m["match_id"],),
        ).fetchall()
    )
    # Replaces history-only lines (negative slots) with the full match.
    conn.execute("DELETE FROM match_players WHERE match_id = ?", (m["match_id"],))
    for p in m["players"]:
        row = player_row(m["match_id"], p)
        if row["badge"] is None and p["account_id"] in known:
            row["badge"], row["badge_source"] = known[p["account_id"]], "current"
        conn.execute(
            f"INSERT OR REPLACE INTO match_players ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )


NOT_SCORED_OUTCOME = 5  # EPlayerMatchOutcome k_EPlayerMatchOutcome_NotScored
MATCH_MODES = {1: "Unranked", 4: "Ranked"}  # ECitadelMatchMode, as deadlock-api names them
GAME_MODES = {1: "Normal"}


def store_history_entry(conn: sqlite3.Connection, account_id: int, h: dict) -> bool:
    """Store one line of a player's match history: their own K/D/A, net worth, hero, team and
    the result, but no damage, healing or MVP rank and no other players. Enough for games
    played and win rate right away; store_match replaces it once the match file is downloaded.
    Returns whether anything new was stored."""
    known = conn.execute("SELECT detailed FROM matches WHERE match_id = ?", (h["match_id"],)).fetchone()
    if known and known[0]:
        return False
    if not known:
        conn.execute(
            """INSERT INTO matches
                 (match_id, start_time, duration_s, match_mode, game_mode, winning_team, fetched_at, detailed,
                  not_scored)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (
                h["match_id"],
                h["start_time"],
                h["match_duration_s"],
                MATCH_MODES.get(h["match_mode"], str(h["match_mode"])),
                GAME_MODES.get(h["game_mode"], str(h["game_mode"])),
                h["match_result"],  # the winning team (checked against deadlock-api)
                int(time.time()),
                int(h.get("player_match_outcome") == NOT_SCORED_OUTCOME) if h.get("player_match_outcome") else None,
            ),
        )
    # The real slot is only in the match file; -account_id keeps lines of two tracked players
    # in the same match apart until then.
    cur = conn.execute(
        """INSERT OR IGNORE INTO match_players
             (match_id, player_slot, account_id, team, hero_id, kills, deaths, assists, net_worth)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            h["match_id"],
            -account_id,
            account_id,
            h["player_team"],
            h["hero_id"],
            h["player_kills"],
            h["player_deaths"],
            h["player_assists"],
            h["net_worth"],
        ),
    )
    return cur.rowcount > 0


def _record(conn, job: str, started: int, error: str | None) -> None:
    with transaction(conn):
        conn.execute(
            """INSERT INTO job_runs (job, last_started_at, last_finished_at, last_error) VALUES (?, ?, ?, ?)
               ON CONFLICT(job) DO UPDATE SET last_started_at = excluded.last_started_at,
                 last_finished_at = excluded.last_finished_at, last_error = excluded.last_error""",
            (job, started, int(time.time()), error),
        )


def sync_account(
    conn: sqlite3.Connection,
    api: DeadlockApi,
    account_id: int,
    settings: Settings,
    full: bool = False,
    fetcher: Fetcher | None = None,
) -> int:
    """Fetch the account's new matches. Returns matches stored.

    Through the Steam bot when one is configured: it sees the player's complete history.
    Otherwise, or when the bot can't read this player, from deadlock-api, which only has the
    matches it happened to collect; the reason is then kept in the account's last_error."""
    fallback_reason = None
    if fetcher is not None:
        try:
            return _sync_from_fetcher(conn, fetcher, account_id, settings)
        except FetcherError as exc:
            if exc.code in ("rate_limited", "quota"):
                # Temporary, and the bot will get there: deadlock-api would only add a partial view.
                log.info("no history for %s right now: %s", account_id, exc)
                with transaction(conn):
                    conn.execute("UPDATE accounts SET last_error = ? WHERE account_id = ?", (str(exc), account_id))
                return 0
            log.warning("Steam bot sync failed for %s (%s); using deadlock-api", account_id, exc)
            fallback_reason = f"Steam bot: {exc} (used deadlock-api instead)"
    return _sync_from_api(conn, api, account_id, settings, full, fallback_reason)


def _sync_from_fetcher(conn: sqlite3.Connection, fetcher: Fetcher, account_id: int, settings: Settings) -> int:
    """Store the player's match history from Valve. Steam limits the bot per day, so this only
    runs when someone asks (the re-pull button, adding the player) and reads just the newest
    page, all pages only the first time. Match files are not downloaded here with the bot's
    budget: only those deadlock-api already has salts for; the rest when a match is opened
    (fetch_match_details). Returns matches newly stored."""
    started = int(time.time())
    fetcher.ensure_ready()
    first_time = not conn.execute(
        "SELECT 1 FROM accounts WHERE account_id = ? AND last_source = 'Steam bot'", (account_id,)
    ).fetchone()
    entries = [
        h
        for h in fetcher.history(account_id, pages=None if first_time else 1)
        if h["game_mode"] == NORMAL_GAME_MODE and h["start_time"] >= settings.backfill_since
    ]
    with transaction(conn):
        stored = sum(store_history_entry(conn, account_id, h) for h in entries)
    enrich_from_deadlock_api(conn, fetcher, account_id)
    with transaction(conn):
        conn.execute(
            """UPDATE accounts SET last_synced_at = ?, last_full_sync_at = ?, last_error = NULL,
                 last_source = 'Steam bot' WHERE account_id = ?""",
            (started, started, account_id),
        )
    update_pending(conn, account_id)
    return stored


def update_pending(conn: sqlite3.Connection, account_id: int) -> None:
    with transaction(conn):
        conn.execute(
            """UPDATE accounts SET pending_matches = (
                 SELECT NULLIF(COUNT(*), 0) FROM matches m JOIN match_players mp ON mp.match_id = m.match_id
                 WHERE mp.account_id = ? AND m.detailed = 0)
               WHERE account_id = ?""",
            (account_id, account_id),
        )


def enrich_from_deadlock_api(conn: sqlite3.Connection, fetcher: Fetcher, account_id: int | None = None) -> int:
    """Download the match files of history-only matches whose salts deadlock-api already has.
    Costs the bot nothing, so it runs on every scheduled sync. Returns matches completed."""
    rows = conn.execute(
        """SELECT DISTINCT m.match_id, mp.account_id FROM matches m
           JOIN match_players mp ON mp.match_id = m.match_id
           JOIN accounts a ON a.account_id = mp.account_id
           WHERE m.detailed = 0 AND (? IS NULL OR mp.account_id = ?) ORDER BY m.match_id DESC""",
        (account_id, account_id),
    ).fetchall()
    done, seen, accounts = 0, set(), set()
    for match_id, owner in rows:
        accounts.add(owner)
        if match_id in seen:
            continue
        seen.add(match_id)
        try:
            match = fetcher.match(match_id, owner, steam=False)
        except FetcherError as exc:
            if exc.code == "unreachable":
                raise
            continue  # no salts there yet, or the file is gone: stays history-only for now
        with transaction(conn):
            store_match(conn, match)
        done += 1
    for owner in accounts:
        update_pending(conn, owner)
    return done


def fetch_match_details(conn: sqlite3.Connection, fetcher: Fetcher, match_id: int) -> None:
    """Someone opened a history-only match: get its file, through deadlock-api if it has the
    salts, else with the bot's daily Steam budget. Raises FetcherError when that can't be done now."""
    owner = conn.execute(
        """SELECT mp.account_id FROM match_players mp JOIN accounts a ON a.account_id = mp.account_id
           WHERE mp.match_id = ? LIMIT 1""",
        (match_id,),
    ).fetchone()
    match = fetcher.match(match_id, owner[0] if owner else None)
    with transaction(conn):
        store_match(conn, match)
    if owner:
        update_pending(conn, owner[0])


def _sync_from_api(
    conn: sqlite3.Connection,
    api: DeadlockApi,
    account_id: int,
    settings: Settings,
    full: bool,
    note: str | None = None,
) -> int:
    """The account's matches since its last sync (with lookback), or its whole history once a day."""
    row = conn.execute(
        "SELECT last_synced_at, last_full_sync_at FROM accounts WHERE account_id = ?", (account_id,)
    ).fetchone()
    started = int(time.time())
    full = (
        full
        or not (row and row["last_synced_at"] and row["last_full_sync_at"])
        or (started - row["last_full_sync_at"] >= FULL_RESYNC_S)
    )
    since = settings.backfill_since if full else row["last_synced_at"] - SYNC_LOOKBACK_S
    stored, min_match_id = 0, None
    while True:
        page = api.matches(
            account_ids=[account_id],
            min_unix_timestamp=since,
            min_match_id=min_match_id,
            order_by="match_id",
            order_direction="asc",
            limit=PAGE_SIZE,
        )
        with transaction(conn):
            for m in page:
                store_match(conn, m)
        stored += len(page)
        if len(page) < PAGE_SIZE:
            break
        min_match_id = page[-1]["match_id"] + 1
    with transaction(conn):
        conn.execute(
            """UPDATE accounts SET last_synced_at = ?, last_error = ?, last_source = 'deadlock-api',
                 pending_matches = NULL, last_full_sync_at = CASE WHEN ? THEN ? ELSE last_full_sync_at END
               WHERE account_id = ?""",
            (started, note, full, started, account_id),
        )
    return stored


def sync_account_safely(
    conn: sqlite3.Connection,
    api: DeadlockApi,
    account_id: int,
    settings: Settings,
    full: bool = False,
    fetcher: Fetcher | None = None,
) -> str | None:
    """sync_account, but a failure is logged and stored on the account instead of raised."""
    try:
        n = sync_account(conn, api, account_id, settings, full=full, fetcher=fetcher)
        log.info("synced account %s%s: %s matches", account_id, " (full)" if full else "", n)
        return None
    except Exception as exc:
        log.exception("sync failed for %s", account_id)
        with transaction(conn):
            conn.execute("UPDATE accounts SET last_error = ? WHERE account_id = ?", (str(exc)[:500], account_id))
        return f"{account_id}: {exc}"


def sync_all_accounts(
    conn: sqlite3.Connection, api: DeadlockApi, settings: Settings, fetcher: Fetcher | None = None
) -> None:
    started = int(time.time())
    errors = []
    for (account_id,) in conn.execute("SELECT account_id FROM accounts ORDER BY account_id").fetchall():
        # keep going with the others
        if error := sync_account_safely(conn, api, account_id, settings, fetcher=fetcher):
            errors.append(error)
    try:
        refresh_profiles(conn, api)
    except Exception as exc:
        log.warning("profile refresh failed: %s", exc)
    _record(conn, "sync", started, "; ".join(errors) or None)


class Welford:
    """Streaming mean / sample SD."""

    __slots__ = ("n", "mean", "m2")

    def __init__(self):
        self.n, self.mean, self.m2 = 0, 0.0, 0.0

    def add(self, x: float) -> None:
        self.n += 1
        delta = x - self.mean
        self.mean += delta / self.n
        self.m2 += delta * (x - self.mean)

    def merge(self, other: "Welford") -> None:
        n = self.n + other.n
        if n:
            delta = other.mean - self.mean
            self.m2 += other.m2 + delta * delta * self.n * other.n / n
            self.mean += delta * other.n / n
            self.n = n

    @property
    def sd(self) -> float:
        return math.sqrt(self.m2 / (self.n - 1)) if self.n > 1 else 0.0


def accumulate(acc: dict, matches: list[dict], by_minute: dict | None = None) -> None:
    """Add every player of the matches to the per-hero stats, and with `by_minute` to the same
    per minute of game length (plus the length itself, under the stat LENGTH)."""
    for m in matches:
        minute = min(m["duration_s"] // 60, MAX_MINUTE)
        for p in m["players"]:
            row = player_row(m["match_id"], p)
            hero = row["hero_id"]
            if by_minute is not None:
                by_minute[(hero, LENGTH, minute)].add(m["duration_s"])
            for stat in scoring.STATS:
                value = scoring.stat_value(row, stat)
                acc[(hero, stat)].add(value)
                if by_minute is not None:
                    by_minute[(hero, stat, minute)].add(value)


def length_baselines(by_minute: dict) -> list[tuple]:
    """Per-hero mean/SD of every scored stat by game length, from `accumulate`'s per-minute
    stats: (hero_id, stat, bucket, n, average length in seconds, mean, sd).

    The buckets hold equal shares of all games (whole minutes, shortest first), so they follow
    the game's pace from patch to patch instead of fixed limits going stale.
    """
    per_minute: Counter = Counter()
    for (_, stat, minute), w in by_minute.items():
        if stat == LENGTH:
            per_minute[minute] += w.n
    total = sum(per_minute.values())
    bucket_of, seen = {}, 0
    for minute in sorted(per_minute):
        middle = seen + per_minute[minute] / 2
        bucket_of[minute] = min(int(middle * LENGTH_BUCKETS / total), LENGTH_BUCKETS - 1)
        seen += per_minute[minute]
    merged: dict = defaultdict(Welford)
    for (hero, stat, minute), w in by_minute.items():
        merged[(hero, stat, bucket_of[minute])].merge(w)
    return [
        (hero, stat, bucket, w.n, merged[(hero, LENGTH, bucket)].mean, w.mean, w.sd)
        for (hero, stat, bucket), w in merged.items()
        if stat != LENGTH and w.n >= LENGTH_MIN_N and w.sd > 0
    ]


def compute_baselines(conn: sqlite3.Connection, api: DeadlockApi, settings: Settings) -> int:
    """Sample matches from the last BASELINE_DAYS and store per-hero mean/SD for every scored stat,
    overall and by game length.

    The sample is spread evenly over one slice per day (the newest matches of each day),
    because ~30k matches is under a day of play: taking only the newest would cover a few hours.
    """
    started = int(time.time())
    window_start = started - settings.baseline_days * 86400
    slices = max(settings.baseline_days, 1)
    per_slice = max(settings.baseline_max_matches // slices, 1)
    acc: dict = defaultdict(Welford)
    by_minute: dict = defaultdict(Welford)
    n_matches, oldest = 0, started
    try:
        for i in range(slices):
            slice_end = started - i * 86400
            slice_start = max(slice_end - 86400, window_start)
            taken, max_match_id = 0, None
            while taken < per_slice:
                page = api.matches(
                    min_unix_timestamp=slice_start,
                    max_unix_timestamp=slice_end,
                    max_match_id=max_match_id,
                    order_by="match_id",
                    order_direction="desc",
                    limit=min(BASELINE_PAGE_SIZE, per_slice - taken),
                )
                if not page:
                    break
                accumulate(acc, page, by_minute)
                taken += len(page)
                oldest = min(oldest, *(_unix(m["start_time"]) for m in page))
                max_match_id = page[-1]["match_id"] - 1
            n_matches += taken
        if n_matches == 0:
            raise RuntimeError("no matches returned for the baseline window")
        with transaction(conn):
            cur = conn.execute(
                "INSERT INTO baseline_snapshots (computed_at, window_start, window_end, n_matches) VALUES (?, ?, ?, ?)",
                (started, oldest, started, n_matches),
            )
            snapshot_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO hero_baselines (snapshot_id, hero_id, stat, n, mean, sd) VALUES (?, ?, ?, ?, ?, ?)",
                [(snapshot_id, hero, stat, w.n, w.mean, w.sd) for (hero, stat), w in acc.items() if w.n > 1],
            )
            conn.executemany(
                "INSERT INTO hero_length_baselines (snapshot_id, hero_id, stat, bucket, n, duration_s, mean, sd)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(snapshot_id, *row) for row in length_baselines(by_minute)],
            )
        log.info("baseline snapshot %s from %s matches", snapshot_id, n_matches)
        _record(conn, "baselines", started, None)
        return snapshot_id
    except Exception as exc:
        _record(conn, "baselines", started, str(exc)[:500])
        raise


def refresh_heroes(conn: sqlite3.Connection, api: DeadlockApi) -> None:
    heroes = api.heroes()
    with transaction(conn):
        for h in heroes:
            images = h.get("images") or {}
            icon = images.get("icon_image_small_webp") or images.get("icon_image_small")
            conn.execute(
                "INSERT OR REPLACE INTO heroes (hero_id, name, icon_url) VALUES (?, ?, ?)", (h["id"], h["name"], icon)
            )


def refresh_ranks(conn: sqlite3.Connection, api: DeadlockApi) -> None:
    """Rank tier names and badge images."""
    ranks = api.ranks()
    with transaction(conn):
        for r in ranks:
            images = r.get("images") or {}
            conn.execute(
                "INSERT OR REPLACE INTO ranks (tier, name, image_url) VALUES (?, ?, ?)",
                (r["tier"], r["name"], images.get("large_webp") or images.get("large")),
            )


PROFILE_BATCH = 100
PROFILE_MAX_AGE_S = 30 * 86400
# A player neither deadlock-api nor Steam had a profile for is asked about again after this:
# deadlock-api only knows players from matches it has itself, so fresh ones show up later.
PROFILE_MISS_RETRY_S = 86400
RANK_MAX_AGE_S = 86400
# A rank looked up this soon after a match is kept on the match as the player's rank in it:
# unranked matches carry none, and ranks drift, so the lookup is only close enough right after.
RANK_SNAPSHOT_WINDOW_S = 2 * 86400


def _due_players(conn: sqlite3.Connection, stale: str, args: tuple, limit: int) -> list[int]:
    """Players of stored matches matching `stale`, those of the most recent matches first."""
    return [
        r[0]
        for r in conn.execute(
            f"""SELECT mp.account_id FROM match_players mp
                JOIN matches m ON m.match_id = mp.match_id
                LEFT JOIN players p ON p.account_id = mp.account_id
                WHERE mp.account_id > 0 AND ({stale})
                GROUP BY mp.account_id ORDER BY MAX(m.start_time) DESC LIMIT ?""",
            (*args, limit),
        )
    ]


def refresh_player_names(
    conn: sqlite3.Connection, api: DeadlockApi, fetcher: Fetcher | None = None, limit: int = 500
) -> int:
    """Steam names, avatars and public friend lists of the players in stored matches: those
    without (or with a month old) profile, and those whose profile is older than one of their
    matches, so friendships from before it are known (see `parties`). deadlock-api first;
    whoever it doesn't know, the bot asks Steam for (its normal Steam connection, not the
    rate-limited Game Coordinator), names and avatars only. Players neither has are retried a
    day later. Returns profiles looked up."""
    now = int(time.time())
    ids = _due_players(
        conn,
        """p.account_id IS NULL OR p.fetched_at < ? OR (p.persona_name IS NULL AND p.fetched_at < ?)
           OR (p.persona_name IS NOT NULL AND p.fetched_at < m.start_time)""",
        (now - PROFILE_MAX_AGE_S, now - PROFILE_MISS_RETRY_S),
        limit,
    )
    for i in range(0, len(ids), PROFILE_BATCH):
        batch = ids[i : i + PROFILE_BATCH]
        profiles = [p for p in api.steam_profiles(batch) if p.get("personaname")]
        found = {p["account_id"]: (p.get("personaname"), p.get("avatarmedium") or p.get("avatar")) for p in profiles}
        friends = {p["account_id"]: p.get("friends") or [] for p in profiles}
        missing = [a for a in batch if a not in found]
        if missing and fetcher is not None:
            try:
                found.update({p["account_id"]: (p["name"], p["avatar_url"]) for p in fetcher.profiles(missing)})
            except FetcherError as exc:
                log.info("profiles of %d players not available from Steam now: %s", len(missing), exc)
        now = int(time.time())
        with transaction(conn):
            conn.executemany(
                """INSERT INTO players (account_id, persona_name, avatar_url, fetched_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(account_id) DO UPDATE SET persona_name = excluded.persona_name,
                     avatar_url = excluded.avatar_url, fetched_at = excluded.fetched_at""",
                [(a, *found.get(a, (None, None)), now) for a in batch],
            )
            for a, lst in friends.items():
                conn.execute("DELETE FROM player_friends WHERE account_id = ?", (a,))
                conn.executemany(
                    "INSERT OR REPLACE INTO player_friends (account_id, friend_id, since) VALUES (?, ?, ?)",
                    [(a, f["account_id"], _unix(f["friend_since"]) if f.get("friend_since") else None) for f in lst],
                )
                conn.execute("UPDATE players SET friends_public = ? WHERE account_id = ?", (int(bool(lst)), a))
    return len(ids)


def fetch_player_stats(conn: sqlite3.Connection, api: DeadlockApi, match_id: int) -> bool:
    """How many matches each player of a match had played before it, in all and on the hero they
    played, and how many of those they won: from the matches deadlock-api has of them, which
    are far from all. Looked up once per match. Returns whether it was looked up now."""
    match = conn.execute(
        "SELECT start_time FROM matches WHERE match_id = ? AND detailed = 1 AND player_stats_at IS NULL", (match_id,)
    ).fetchone()
    if match is None:
        return False
    players = conn.execute(
        "SELECT account_id, hero_id FROM match_players WHERE match_id = ? AND account_id > 0", (match_id,)
    ).fetchall()
    stats = api.player_hero_stats([p["account_id"] for p in players], max_unix_timestamp=match["start_time"] - 1)
    totals, on_hero = defaultdict(int), {}
    for s in stats:
        totals[s["account_id"]] += s["matches_played"]
        on_hero[(s["account_id"], s["hero_id"])] = (s["matches_played"], s["wins"])
    with transaction(conn):
        conn.executemany(
            """UPDATE match_players SET hero_matches = ?, hero_wins = ?, total_matches = ?
               WHERE match_id = ? AND account_id = ?""",
            [
                (*on_hero.get((a, p["hero_id"]), (0, 0)), totals[a], match_id, a)
                for p in players
                for a in [p["account_id"]]
            ],
        )
        conn.execute("UPDATE matches SET player_stats_at = ? WHERE match_id = ?", (int(time.time()), match_id))
    return True


def refresh_player_ranks(conn: sqlite3.Connection, api: DeadlockApi, limit: int = 500) -> int:
    """Each player's rank after their latest ranked match (deadlock-api), refreshed daily, those
    of recent matches first. Players without a rank from the match itself also get it on their
    matches from the last two days, as their rank at the time. Returns players looked up."""
    now = int(time.time())
    ids = _due_players(conn, "p.badge_fetched_at IS NULL OR p.badge_fetched_at < ?", (now - RANK_MAX_AGE_S,), limit)
    for i in range(0, len(ids), PROFILE_BATCH):
        batch = ids[i : i + PROFILE_BATCH]
        ranks = {r["account_id"]: r for r in api.player_ranks(batch)}
        now = int(time.time())
        rows = []
        for a in batch:
            r = ranks.get(a) or {}
            last = r.get("last_match") or {}
            rows.append((a, r.get("badge") or 0, last.get("start_time") if r.get("badge") else None, now))
        with transaction(conn):
            conn.executemany(
                """INSERT INTO players (account_id, fetched_at, badge, badge_at, badge_fetched_at)
                   VALUES (?, 0, ?, ?, ?)
                   ON CONFLICT(account_id) DO UPDATE SET badge = excluded.badge, badge_at = excluded.badge_at,
                     badge_fetched_at = excluded.badge_fetched_at""",
                rows,
            )
            conn.executemany(
                """UPDATE match_players SET badge = ?, badge_source = 'current'
                   WHERE account_id = ? AND badge IS NULL
                     AND match_id IN (SELECT match_id FROM matches WHERE start_time >= ?)""",
                [(badge, a, now - RANK_SNAPSHOT_WINDOW_S) for a, badge, _, _ in rows if badge],
            )
    return len(ids)


def refresh_profiles(conn: sqlite3.Connection, api: DeadlockApi) -> None:
    ids = [r[0] for r in conn.execute("SELECT account_id FROM accounts")]
    profiles = api.steam_profiles(ids)
    with transaction(conn):
        for p in profiles:
            conn.execute(
                "UPDATE accounts SET persona_name = ?, avatar_url = ? WHERE account_id = ?",
                (p.get("personaname"), p.get("avatarmedium") or p.get("avatar"), p["account_id"]),
            )


# How long after a new game version to keep waiting for deadlock-api to rebuild its copy of the
# game files, and how often to look meanwhile (each look downloads ~8 MB).
GAME_DATA_WAIT_S = 86400
GAME_DATA_RETRY_S = 3600


def refresh_game_data(conn: sqlite3.Connection, api: DeadlockApi, force: bool = False) -> bool:
    """Update detector: notice a new game version (Steam's client version, through deadlock-api)
    and fetch the items, heroes and shop prices for it. Cheap when nothing changed: one small
    request. Returns whether new game data was stored."""
    now = int(time.time())
    info = api.steam_info()
    version = int(info["client_version"])
    with transaction(conn):
        if conn.execute("SELECT 1 FROM game_versions WHERE client_version = ?", (version,)).fetchone() is None:
            log.info("new game version %s (built %s)", version, info.get("version_datetime"))
            conn.execute(
                "INSERT INTO game_versions (client_version, version_datetime, seen_at) VALUES (?, ?, ?)",
                (version, info.get("version_datetime"), now),
            )
    stored = {r["kind"]: r for r in conn.execute("SELECT kind, client_version, hash FROM game_data")}
    if not force and stored.get("items") and stored["items"]["client_version"] == version:
        return False
    seen_at = conn.execute("SELECT seen_at FROM game_versions WHERE client_version = ?", (version,)).fetchone()[0]
    last_try = conn.execute("SELECT last_started_at FROM job_runs WHERE job = 'game_data_fetch'").fetchone()
    tried = (last_try[0] or 0) if last_try else 0
    if not force and stored and tried >= seen_at and now - tried < GAME_DATA_RETRY_S:
        return False  # still waiting for deadlock-api's rebuild; don't download it again yet
    _record(conn, "game_data_fetch", now, None)
    blobs = {"items": api.asset_items(), "heroes": api.asset_heroes(), "generic": api.generic_data()}
    texts = {k: json.dumps(v, separators=(",", ":"), sort_keys=True) for k, v in blobs.items()}
    hashes = {k: hashlib.sha256(t.encode()).hexdigest() for k, t in texts.items()}
    unchanged = stored and all(stored.get(k) and stored[k]["hash"] == hashes[k] for k in ("items", "heroes"))
    if unchanged and not force and now - seen_at < GAME_DATA_WAIT_S:
        log.info("game version %s: deadlock-api still serves the old game data; trying again later", version)
        return False
    with transaction(conn):
        for kind, text in texts.items():
            conn.execute(
                """INSERT OR REPLACE INTO game_data (kind, client_version, fetched_at, hash, json)
                   VALUES (?, ?, ?, ?, ?)""",
                (kind, version, now, hashes[kind], text),
            )
        conn.execute("UPDATE game_versions SET data_at = ? WHERE client_version = ?", (now, version))
    log.info("game data for version %s stored%s", version, " (unchanged)" if unchanged else "")
    return True


def refresh_player_builds(conn: sqlite3.Connection, api: DeadlockApi, account_id: int, live: bool = False) -> bool:
    """A tracked player's own in-game builds: deadlock-api's stored copy, and with `live` also
    what Valve's build service says now (asked through deadlock-api), which knows builds made
    minutes ago. The live answer only adds to the stored copy: the service at times answers
    with an empty list for a player who has builds, and that must not empty the page.
    Returns whether the live answer had any builds."""
    steam = api.builds_by_author(account_id) if live else []
    builds = [*api.builds(author_id=account_id, only_latest="true", limit=200, sort_by="updated_at"), *steam]
    latest: dict[int, dict] = {}
    for b in builds:  # by-author returns every version: keep the newest of each build
        hb = b.get("hero_build") or {}
        old = latest.get(hb.get("hero_build_id"))
        if old is None or (hb.get("version") or 0) > (old["hero_build"].get("version") or 0):
            latest[hb.get("hero_build_id")] = b
    with transaction(conn):
        conn.execute(
            "INSERT OR REPLACE INTO player_builds (account_id, fetched_at, source, json) VALUES (?, ?, ?, ?)",
            (account_id, int(time.time()), "steam" if steam else "search", json.dumps(list(latest.values()))),
        )
    return bool(steam)

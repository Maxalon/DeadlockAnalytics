"""The site for the browser tests: the fixtures' game data and a tracked player with a few
matches of different lengths, no scheduler, no network.

python -m tests.browser.serve <port>
"""

import json
import sys
import tempfile
from pathlib import Path

import uvicorn

from app import db, jobs
from app.config import Settings
from app.main import create_app
from tests.conftest import FIXTURES, growing_with_length, insert_length_baselines, insert_snapshot
from tests.test_theorycraft import GameApi

PLAYER = 113956776  # Vindicta in the fixture match
LENGTHS_S = (1613, 1200, 2700, 2000, 3226, 1500, 2400, 1800)


def seed_player(conn) -> None:
    """The fixture match eight times over, each a different length, with baselines for both scores."""
    match = json.loads((FIXTURES / "match_115701682.json").read_text())[0]
    rows = json.loads((FIXTURES / "baselines_2026-10-13.json").read_text())["rows"]
    baselines = {(r["hero_id"], r["stat"]): (r["mean"], r["sd"]) for r in rows}
    with db.transaction(conn):
        conn.execute("INSERT INTO accounts (account_id, added_at, last_full_sync_at) VALUES (?, 0, 0)", (PLAYER,))
        for i, length in enumerate(LENGTHS_S):
            again = {**match, "match_id": match["match_id"] + i, "start_time": f"2026-10-12 2{i % 4}:{10 + i}:00"}
            jobs.store_match(conn, {**again, "duration_s": length})
    insert_length_baselines(conn, insert_snapshot(conn, baselines), growing_with_length(baselines))


def main(port: int) -> None:
    settings = Settings(database_path=str(Path(tempfile.mkdtemp()) / "browser.sqlite3"), run_scheduler=False)
    api = GameApi()
    app = create_app(settings, api=api)
    conn = db.connect(settings.database_path)
    jobs.refresh_game_data(conn, api)
    seed_player(conn)
    conn.close()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]))

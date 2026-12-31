"""The site for the browser tests: the fixtures' game data, no scheduler, no network.

python -m tests.browser.serve <port>
"""

import sys
import tempfile
from pathlib import Path

import uvicorn

from app import db, jobs
from app.config import Settings
from app.main import create_app
from tests.test_theorycraft import GameApi
from tests.test_web import make_clip


def main(port: int) -> None:
    folder = Path(tempfile.mkdtemp())
    for name, shape in (("first", [3840, 2160]), ("second", [1080, 1920])):
        make_clip(folder / "clips", name, title=f"The {name} clip", shape=shape)
    settings = Settings(
        database_path=str(folder / "browser.sqlite3"), clips_path=str(folder / "clips"), run_scheduler=False
    )
    api = GameApi()
    app = create_app(settings, api=api)
    conn = db.connect(settings.database_path)
    jobs.refresh_game_data(conn, api)
    conn.close()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]))

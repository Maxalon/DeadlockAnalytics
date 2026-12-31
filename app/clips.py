"""The Clips page: finished videos from a folder the site can only read.

One folder per clip, written by `clips/publish` on the server:

    <clips path>/<name>/clip.json    {"title", "made_at", "match_id"?, "shape"?, "versions": [{"file", "label"}]}
                                     "shape" is [width, height]; without it the page takes 16:9
    <clips path>/<name>/poster.jpg   the picture shown before it plays
    <clips path>/<name>/<file>       the videos; the first version is the one the page plays

A folder without a readable clip.json isn't a clip (yet), so a half-copied one never shows.
"""

import json
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
FILE = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\.(mp4|jpg)")
TYPES = {"mp4": "video/mp4", "jpg": "image/jpeg"}


def read(folder: Path) -> dict | None:
    """One clip as the page shows it, or None if the folder doesn't hold a whole one."""
    if not NAME.fullmatch(folder.name):
        return None
    try:
        about = json.loads((folder / "clip.json").read_text(encoding="utf-8"))
        versions = [
            {"file": v["file"], "label": str(v["label"]), "size": (folder / v["file"]).stat().st_size}
            for v in about["versions"]
            if FILE.fullmatch(v["file"])
        ]
        if not versions:
            return None
        match_id = about.get("match_id")
        width, height = (int(n) for n in about.get("shape") or (16, 9))
        if width <= 0 or height <= 0:
            return None
        return {
            "name": folder.name,
            "title": str(about["title"]),
            "made_at": int(about["made_at"]),
            "match_id": None if match_id is None else int(match_id),
            "shape": [width, height],
            "versions": versions,
            "poster": (folder / "poster.jpg").is_file(),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def listing(path: str) -> list[dict]:
    """Every clip, newest first."""
    try:
        folders = [f for f in Path(path).iterdir() if f.is_dir()]
    except OSError:
        return []
    return sorted(filter(None, map(read, folders)), key=lambda c: c["made_at"], reverse=True)


def register(app: FastAPI, render, path: str) -> None:
    @app.get("/clips", response_class=HTMLResponse)
    def clips(request: Request):
        return render(request, "clips.html", clips=listing(path))

    @app.get("/clips/{name}/{file}")
    def clip_file(name: str, file: str, download: bool = False):
        # Both names are checked against a pattern without dots or slashes, so nothing outside is reachable.
        if not NAME.fullmatch(name) or not FILE.fullmatch(file):
            raise HTTPException(404)
        target = Path(path) / name / file
        if not target.is_file():
            raise HTTPException(404)
        kind = TYPES[file.rsplit(".", 1)[1]]
        return FileResponse(target, media_type=kind, filename=f"{name}-{file}" if download else None)

"""FastAPI app: server-rendered pages, no client-side framework."""

import hashlib
import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import charts, jobs, queries, scoring, theorycraft
from .api import DeadlockApi
from .config import Settings
from .db import connect, init, transaction
from .fetcher import Fetcher, FetcherError
from .scheduler import Scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
HERE = Path(__file__).parent
PAGE_SIZE = 50
TREND_MATCHES = 100  # the player page's charts, and the matches a player's own average is taken over


def create_app(
    settings: Settings | None = None, api: DeadlockApi | None = None, fetcher: Fetcher | None = None
) -> FastAPI:
    settings = settings or Settings()
    setup = connect(settings.database_path)
    init(setup)
    if settings.database_path != ":memory:":
        setup.close()
    if fetcher is None and settings.fetcher_url:
        fetcher = Fetcher(settings.fetcher_url)
    scheduler = Scheduler(settings, api or DeadlockApi(settings.api_base, settings.api_key), fetcher)
    local = threading.local()

    def db():
        # sqlite3 connections must not be shared between FastAPI's worker threads.
        if settings.database_path == ":memory:":
            return setup
        if getattr(local, "conn", None) is None:
            local.conn = connect(settings.database_path)
        return local.conn

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.run_scheduler:
            scheduler.start()
        yield
        scheduler.stop()

    app = FastAPI(title="Deadlock Analytics", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.scheduler = scheduler
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def same_origin_posts(request: Request, call_next):
        # No login (Tailscale is the access control), so stop other sites from submitting
        # forms here through the browser: a cross-site POST carries a foreign Origin.
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return PlainTextResponse("Cross-site request refused", status_code=403)
        return await call_next(request)

    templates = Jinja2Templates(directory=HERE / "templates")
    versions: dict[str, str] = {}

    def asset(name: str) -> str:
        """/static/<name>?v=<content hash>: browsers may cache it forever, a deploy changes the URL."""
        if name not in versions:
            path = HERE / "static" / name
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10] if path.is_file() else "0"
            versions[name] = f"/static/{name}?v={digest}"
        return versions[name]

    templates.env.globals["asset"] = asset
    templates.env.globals["labels"] = scoring.LABELS
    templates.env.filters["dt"] = lambda ts: (
        datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M UTC") if ts else "—"
    )
    # Short date for lists; the page's script turns <time> elements into the viewer's local time.
    templates.env.filters["day"] = lambda ts: datetime.fromtimestamp(ts, UTC).strftime("%b %-d, %H:%M") if ts else "—"
    templates.env.filters["iso"] = lambda ts: datetime.fromtimestamp(ts, UTC).isoformat() if ts else ""
    # 30419 -> 30.4k: compact numbers where space is short.
    templates.env.filters["k"] = lambda v: "—" if v is None else f"{v / 1000:.1f}k" if abs(v) >= 10000 else f"{v:,.0f}"
    templates.env.filters["mins"] = lambda s: f"{s // 60}:{s % 60:02d}"
    templates.env.filters["num"] = lambda v: "—" if v is None else f"{v:,.0f}"
    templates.env.filters["signed"] = lambda v, d=2: "—" if v is None else f"{v:+.{d}f}"

    def render(request: Request, name: str, **ctx):
        ctx.setdefault("heroes", queries.heroes(db()))
        ctx["theme"] = "light" if request.cookies.get("theme") == "light" else "dark"
        me = theorycraft.me_id(request)
        ctx.setdefault("me", me and db().execute("SELECT * FROM accounts WHERE account_id = ?", (me,)).fetchone())
        return templates.TemplateResponse(request, name, ctx)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return render(
            request,
            "index.html",
            accounts=queries.accounts(db()),
            jobs=queries.job_runs(db()),
            snapshot=queries.latest_snapshot(db()),
        )

    def add_tracked(account_id: int) -> None:
        with transaction(db()) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO accounts (account_id, added_at) VALUES (?, ?)", (account_id, int(time.time()))
            )
        scheduler.request_account_sync(account_id)

    @app.get("/accounts", response_class=HTMLResponse)
    def accounts_page(request: Request, error: str | None = None, bot_error: str | None = None):
        bot, bot_status = None, None
        if fetcher is not None:
            try:
                bot = fetcher.friends()
                bot_status = fetcher.status()
            except FetcherError as exc:
                bot_error = bot_error or str(exc)
        accounts = queries.accounts(db())
        return render(
            request,
            "accounts.html",
            accounts=accounts,
            error=error,
            bot_enabled=fetcher is not None,
            bot=bot,
            bot_status=bot_status,
            bot_error=bot_error,
            tracked={a["account_id"] for a in accounts},
        )

    # The Steam bot's friend requests are handled here by hand; the bot never accepts one on
    # its own, so nobody can make it befriend (and fetch) arbitrary accounts.
    @app.post("/bot/friends/decline-all")
    def bot_decline_all():
        if fetcher is None:
            raise HTTPException(404)
        try:
            fetcher.decline_all()
        except FetcherError as exc:
            return RedirectResponse(f"/accounts?bot_error={quote(str(exc))}#bot", status_code=303)
        return RedirectResponse("/accounts#bot", status_code=303)

    @app.post("/bot/friends/{account_id}/{action}")
    def bot_friend_action(account_id: int, action: str):
        track = action == "accept-track"
        if fetcher is None or action not in {"accept", "accept-track", "decline", "remove", "block", "unblock"}:
            raise HTTPException(404)
        try:
            fetcher.friend_action(account_id, "accept" if track else action)
        except FetcherError as exc:
            return RedirectResponse(f"/accounts?bot_error={quote(str(exc))}#bot", status_code=303)
        if track:
            add_tracked(account_id)
        return RedirectResponse("/accounts#bot", status_code=303)

    @app.post("/accounts")
    def add_account(account: str = Form(...)):
        try:
            account_id = queries.parse_account_id(account)
        except ValueError as exc:
            return RedirectResponse(f"/accounts?error={quote(str(exc))}", status_code=303)
        add_tracked(account_id)
        return RedirectResponse("/accounts", status_code=303)

    @app.post("/accounts/{account_id}/delete")
    def remove_account(account_id: int):
        # Stops tracking; already-stored matches stay (other tracked players may share them).
        with transaction(db()) as conn:
            conn.execute("DELETE FROM accounts WHERE account_id = ?", (account_id,))
        return RedirectResponse("/accounts", status_code=303)

    @app.post("/sync")
    def sync_now():
        scheduler.request_sync()
        return RedirectResponse("/", status_code=303)

    @app.post("/players/{account_id}/sync")
    def resync_player(account_id: int):
        if db().execute("SELECT 1 FROM accounts WHERE account_id = ?", (account_id,)).fetchone():
            scheduler.request_account_sync(account_id)
        return RedirectResponse(app.url_path_for("player", account_id=account_id), status_code=303)

    @app.get("/players/{account_id}", response_class=HTMLResponse)
    def player(request: Request, account_id: int, page: int = 1):
        account = db().execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
        # Without the Steam bot, viewing a tracked player re-pulls their history from deadlock-api
        # in the background (the page reloads itself once it's done, see player.html). The bot's
        # Steam budget is only spent on the re-pull button.
        recent = time.time() - (account["last_full_sync_at"] or 0) < settings.view_sync_cooldown_s if account else True
        if fetcher is None and not recent:
            scheduler.request_account_sync(account_id)
        page = max(page, 1)
        matches = queries.player_matches(db(), settings.database_path, account_id, PAGE_SIZE, (page - 1) * PAGE_SIZE)
        if account is None and not matches:
            raise HTTPException(404, "Account not tracked")
        trend = list(reversed(queries.player_matches(db(), settings.database_path, account_id, TREND_MATCHES)))
        average = queries.own_average(trend)
        hero_names = {h: r["name"] for h, r in queries.heroes(db()).items()}
        return render(
            request,
            "player.html",
            account=account,
            account_id=account_id,
            matches=matches,
            page=page,
            page_size=PAGE_SIZE,
            heroes_played=queries.hero_summary(db(), account_id),
            chart=charts.score_trend(trend, hero_names),
            adjusted_chart=charts.adjusted_trend(trend, hero_names, average),
            average=average,
            trend_matches=TREND_MATCHES,
            syncing=account is not None and scheduler.is_syncing(account_id),
        )

    @app.get("/matches/{match_id}", response_class=HTMLResponse)
    def match(request: Request, match_id: int):
        data = queries.scored_match(db(), settings.database_path, match_id)
        if data is None:
            raise HTTPException(404, "Match not stored (only matches of tracked accounts are)")
        tracked = {r["account_id"] for r in db().execute("SELECT account_id FROM accounts")}
        fetching, fetch_error = False, None
        if not data["match"]["detailed"] and fetcher is not None:
            # Opening a match without details fetches them (deadlock-api's salts, else the bot's
            # daily Steam budget); the page reloads itself until they're in.
            error = scheduler.match_errors.get(match_id)
            if not scheduler.is_fetching_match(match_id) and (error is None or time.time() - error[1] > 120):
                scheduler.request_match_details(match_id)
            fetching = scheduler.is_fetching_match(match_id)
            fetch_error = None if fetching or error is None else error[0]
        unknown = [p for p in data["players"] if p["persona_name"] is None or p["current_badge"] is None]
        need_stats = data["match"]["detailed"] and data["match"]["player_stats_at"] is None
        if need_stats or any(p["account_id"] > 0 for p in unknown):
            scheduler.request_player_info(match_id if need_stats else None)  # shown on the next visit
        return render(
            request,
            "match.html",
            tracked=tracked,
            fetching=fetching,
            fetch_error=fetch_error,
            ranks=queries.ranks(db()),
            **data,
        )

    @app.get("/model", response_class=HTMLResponse)
    def model(request: Request):
        snap = queries.latest_snapshot(db())
        table = queries.snapshot_table(db(), snap["snapshot_id"]) if snap else []
        return render(
            request,
            "model.html",
            snapshot=snap,
            table=table,
            stats=scoring.STATS,
            by_length_since=queries.by_length_since(db()),
            trend_matches=TREND_MATCHES,
            length_buckets=jobs.LENGTH_BUCKETS,
        )

    @app.get("/theme")
    def set_theme(to: str = "dark", next: str = "/"):
        # Only same-site paths, so this can't be used as an open redirect. Browsers read "\\" as "/",
        # so "/\\evil.example" counts as off-site too; the rebuilt "/" + path can never carry a host.
        parts = urlsplit(next.replace("\\", "/"))
        same_site = not parts.scheme and not parts.netloc and next.startswith("/")
        resp = RedirectResponse("/" + next.lstrip("/") if same_site else "/", status_code=303)
        resp.set_cookie("theme", "light" if to == "light" else "dark", max_age=365 * 86400, samesite="lax")
        return resp

    theorycraft.register(app, render, db, scheduler.api, HERE / "static", fetcher)

    @app.get("/healthz")
    def healthz():
        db().execute("SELECT 1")
        return {"ok": True}

    return app

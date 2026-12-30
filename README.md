# DeadlockAnalytics

A self-hosted website with continuously updated analytics and game statistics for the
Deadlock accounts the operator configures.

What it shows, per tracked account:

- every Normal-mode (ranked + unranked) match since 2026-01-06, when Valve started reporting MVP ranks
- a reconstruction of **Valve's MVP score** for every player in each match, broken down by stat,
  next to Valve's actual MVP / Key Player result. The model is explained on the `/model` page
  and derived in `research/mvp-115701682/REPORT.md`
- your score against the match's MVP score over time, and per-hero results

## How it works

A FastAPI app with server-rendered pages and a background thread, plus a SQLite file on a
volume. Optionally a second container, the fetcher (`fetcher/`), reads tracked players' matches
from Valve through a Steam account of your own that the players add as a friend.

| Job | Default interval | What it does |
|---|---|---|
| Account sync | 15 min | With the fetcher: completes history-only matches whose salts deadlock-api already has (free). Without it: fetches new matches of every tracked account (all 12 players) from `api.deadlock-api.com/v1/matches/metadata` |
| Hero baselines | daily | Samples 30,000 recent matches spread over the last 7 days and stores per-hero mean/SD for each scored stat |
| Heroes / profiles | daily / each sync | Hero names and icons; Steam persona names and avatars |

Each match is scored against the baseline snapshot computed right after it, so old matches
keep the baselines of their own patch. Baselines always come from
[deadlock-api.com](https://deadlock-api.com). Without the fetcher, tracked matches do too, but
it only has the matches it happened to collect, usually 30–90 minutes after they end.

With the fetcher, a player's whole match history is stored at once; the match files (all 12
players, damage, healing, MVP ranks) follow. Downloading those needs a per-match key ("salt")
that Steam hands out sparingly, so the fetcher asks deadlock-api for it first, which already has
the salts of most matches. The bot itself keeps to a daily budget per Steam account like
deadlock-api's ingest tool (40 salts, 20 history pages per 24 h) and only spends it on request:
a player's history when you press "Re-pull matches" (the newest page; all pages when the player
is added), a match's file when you open a match that has no details yet. `/accounts` shows
what's left. Salts the bot fetches are handed to deadlock-api in return (`CONTRIBUTE_SALTS=0`
turns that off).

Match pages show every player's Steam name, avatar and rank. Names come from deadlock-api,
or for players it doesn't know yet from Steam through the bot's ordinary Steam connection (not
Deadlock's Game Coordinator, so outside the daily budget). Ranks: the badge a player entered a
ranked match with (from the match file); otherwise their rank after their latest ranked match
from deadlock-api, kept on the match when looked up within two days of it, else shown as "now".
Unranked matches carry no ranks of their own. The page also notes the matchmaking pool a match
was made in (low-priority, new-player, high-skill parties), each player's games and win rate on
their hero before the match (from deadlock-api's matches only, so a rough sample), and likely
parties: Valve doesn't record who queued together, so teammates who were Steam friends before
the match (public friend lists, via deadlock-api) are marked as a party.

Accounts are added and removed at `/accounts` (SteamID3, SteamID64 or a
`steamcommunity.com/profiles/…` link). There is no login, so run it on a private network or
behind an authenticating proxy.

## Items, heroes and builds

For theorycrafting on the go (installable on Android: open the site in Chrome, "Add to Home
screen"; the last game data stays available offline). Styled after the game's own UI:

- `/items`: the shop, by category and tier. Tapping an item (hovering on desktop) shows its
  tooltip as in the game: stats, passive/active blocks with cooldowns, what it builds from and into.
  Scaling is drawn as in the game (from its own panel layouts and stylesheets): the stat's
  arrow with `x0.61` in a value's corner, and scaled ability boxes tinted in the stat's colour.
  In the build editor a value changed by the build shows as in the game's detail view, the
  base value struck through next to the current one: spirit scaling at the build's spirit
  power, and durations, ranges and radii with its ability duration, range and radius bonuses.
  Numbers keep the decimals the game data has, up to two (scaling multipliers two as well).
  Clicking a calculated value opens its breakdown, like the game's stat formula panel: base,
  what each stat adds and where that stat comes from, and the total to two decimals.
  On a phone, tooltips and the editor's forms open in a sheet from the bottom edge. It closes
  with a swipe down (on its bar, or on its content once that is scrolled to the top), a tap
  outside it, or the phone's back gesture. With a mouse it has a close button instead of the grip.
- `/heroes/<id>`: weapon, vitality and spirit stats, per-level gains, every ability with its
  tooltip and 1/2/5 AP upgrades, and the investment payoffs of each shop category.
- `/builds`: pick a hero, then browse the builds people published in the game (deadlock-api's
  mirror of Valve's build browser). A build shows its categories, annotations and ability order.
  `/players/<id>/builds` lists a tracked player's own in-game builds.
- `/planner`: a build editor like the game's: named categories with descriptions and an
  optional flag, items with annotations, sell priority and, for imbue items, the game's
  "Imbue Target" (the ability the shop suggests and Quickbuy picks), the ability point order,
  souls per category with investment bonuses, and summed stats. Any in-game build opens in it
  unchanged.
  The ability order is drawn as in the game, but its steps can be moved without starting over:
  drag one (on a touch screen hold it first) or tap it for buttons. It stops where its own
  ability's unlock or upgrades would get out of order.
  "Layout in the game" shows the categories as the game's shop will: arranged automatically
  until a box is resized by hand, moved by dragging (hold first on a touch screen). The sizes
  are the game's own (`app/static/build-layout.js`), checked against real builds in
  `tests/browser/layout.test.js`. A build has up to three tags, as in the game.
  Builds are saved per player ("Who are you?" in the menu). On phones it has Build / Shop /
  Abilities / Layout / Stats tabs.
- "Export" in the editor: the build as text (Markdown) to copy, share or download, for pasting
  into a chat with an AI. It holds what is set up in the editor, as it is now, saved or not:
  the hero, name and description, the categories (core or optional, with their descriptions),
  their items by name with imbue target, sell priority and note, and the ability order (the
  abilities named once, then each step by number). No tooltips or stats. It is written in the
  browser, so it works without the fetcher.
- "Publish to game" (needs the fetcher): the Steam bot publishes the build to the game's build
  browser, then you search its build ID in game. Published builds are public and authored by the
  bot account; `BOT_BUILD_PUBLISHES_PER_DAY` (default 20) limits them.

Game data is deadlock-api's datamined copy of the game files. The site checks the game version
every 15 minutes (`GAME_DATA_INTERVAL_S`) and reloads items and heroes when it changes; until
deadlock-api has rebuilt its copy for the new version it keeps the old one and looks again
hourly. `/patches` lists the versions seen and Valve's patch notes.

## Running it

CI publishes `ghcr.io/maxalon/deadlockanalytics:latest` on every push to `main`.

```sh
cp .env.example .env    # all settings are optional and documented there
docker compose up -d
```

`compose.yml` publishes no ports: it joins an external Docker network named `edge` for a
reverse proxy. Adjust that to your setup. Data lives in the `deadlock_data` volume.

The fetcher needs a Steam account with Deadlock access, logged in once with
`docker compose run --rm -it fetcher npm run login`. Players then send it a friend request, which
you accept, decline or block at `/accounts`; the bot never accepts one on its own.
Until then the site falls back to deadlock-api, and `/accounts` shows which source each sync used.
If the bot loses its game session (the Game Coordinator restarts on every game update) it says
hello again until the GC takes it back; if it stays without one for 15 minutes, or Steam stops
answering its checks, the fetcher exits and Docker's restart policy starts it fresh
(`BOT_MAX_OFFLINE_MINUTES`). It doesn't while it waits for a new `npm run login` or for someone
playing on the bot account.

To keep the container up to date, either enable the systemd timer in `deploy/`, or use the
optional `deploy` job in CI, which runs `deploy/remote-deploy.sh` on the host over SSH. That job
skips itself unless its secrets are configured.

## Development

```sh
pip install -e ".[dev]"
pytest
ruff check app tests && ruff format --check app tests
DATABASE_PATH=./dev.sqlite3 uvicorn app.main:create_app --factory --reload
```

The pages are also tested in a real browser, on a phone-sized touch screen and with a mouse
(`tests/browser`, Node 22 and Playwright; it starts the site itself with the fixtures' game data):

```sh
cd tests/browser && npm ci && npx playwright install chromium && npm test
```

Settings are documented in `.env.example`.

# Clips

Vertical shorts from Deadlock replays, made on the server. Nothing is recorded by hand: Valve's
replay is played in the real game by [deadlock-renderer](https://github.com/deadlock-api/deadlock-renderer).

    clips/short 163161668 "skating with the Bebop"    # makes the plan and shows it
    clips/short 163161668 --render                    # renders it once you like it

1. **Timeline** (`shorts/timeline.py`): the replay as a short text. Kills, multi-kills, ults, successful
   parries, all-chat, leavers, objectives, and enemies who stay close without hurting each other.
2. **Plan** (`shorts/director.py`, `ask`): Claude finds the match's vibe and returns title, clips and captions.
3. **Check** (`shorts/check.py`): every time and event has to be in the timeline, quotes have to be
   all-chat by the letter, named heroes have to be part of what is shown. What fails goes back to Claude,
   and a plan that stays wrong is never rendered. An edited `plan.json` is checked again before rendering.
4. **Film** (`shorts/film.py`, `film.sh`): one clip each at 1080x1920. The camera keeps one height: the game's own
   snaps up and down when the player crouches, and refilming can't mend that.
5. **Look and mend** (`shorts/inspect.py`, `shorts/mend.py`): every frame is compared with the ones before it.
   Where a clip shows an old picture again or hitches for up to a fortieth of a second, those frames are worked
   out from their neighbours (`shorts/between.py`). Longer moments are filmed again and put in, unless they would
   flash there. A clip that stays broken is never used. `part-<n>.png` shows 24 consecutive frames of each clip.
6. **Cut**: captions, and the clips in one video.

The renderer is patched for a slow GPU. The game waits only about 0.2 s for a frame to be finished, then gets
ahead and presents images it never drew into, and an old picture is filmed. `DLR_MAX_FPS` gives every frame time:
2 a second for 1080p, 0.5 for 4K. It films one frame per replay tick (64/s, played at 60), or two for screens with
120 Hz: `DLR_FILM_FPS=128 DLR_PLAYBACK_FPS=120`.

`film.sh` films any job of the renderer that way, and `publish` puts the result on the site's Clips page.

`guard.sh` keeps the renderer out of the way: it waits for, and freezes during, any other video encoding
on the server (Jellyfin). Everything lands in `$CLIPS_DIR/shorts/<match>/`: `timeline.txt`, `plan.json`,
`part-<n>.png`, `short.mp4`. Shorts are silent for now.

## Setup

`$CLIPS_DIR` (default `~/deadlock-clips`, mode 700) is outside of the repository and holds everything
private:

- `renderer/`: deadlock-renderer at commit `52a7bb4` with `clips/renderer/deadlock-renderer.patch` applied and
  `clips/renderer/docker-compose.override.yml` next to its compose file. Its own `.env` has the Steam login.
- `.env` with `SHORT_ACCOUNT=<the player's account id>`.

Claude Code has to be installed and signed in for the user who runs `clips/short`; the plan is made with that
login (`clips/ask`), without tools. What it gets: the timeline, so hero names, times and the match's chat, but
no player names or ids.

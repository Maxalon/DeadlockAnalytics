# Clips

Vertical shorts from Deadlock replays, made on the server. Nothing is recorded by hand: Valve's
replay is played in the real game by [deadlock-renderer](https://github.com/deadlock-api/deadlock-renderer).

    clips/short 163161668 "skating with the Bebop"    # makes the plan and shows it
    clips/short 163161668 --render                    # renders it once you like it

1. **Timeline** (`shorts/timeline.py`): the replay as a short text. Kills, multi-kills, ults, successful
   parries, all-chat, leavers, objectives, and enemies who stay close without hurting each other.
2. **Plan** (`shorts/director.py`): Claude finds the match's vibe and returns title, clips and captions.
3. **Check** (`shorts/check.py`): every time and event has to be in the timeline, quotes have to be
   all-chat by the letter, named heroes have to be part of what is shown. What fails goes back to Claude,
   and a plan that stays wrong is never rendered. An edited `plan.json` is checked again before rendering.
4. **Film** (`shorts/film.py`, `render.sh`): one clip each at 1080x1920, then captions and the cut.

5. **Look** (`shorts/inspect.py`): every frame is compared with the ones before it. A clip that shows an old
   picture again or hitches is not put together. `part-<n>.png` shows 24 consecutive frames of each clip.

The renderer is patched for a slow GPU. A game that gets ahead of it presents images it never drew into, and an
old picture is filmed. `DLR_MAX_FPS` (2 here) gives every frame time to finish, so a minute of video takes over
half an hour. It also films one frame per replay tick (64/s), played at 60.

`guard.sh` keeps the renderer out of the way: it waits for, and freezes during, any other video encoding
on the server (Jellyfin). Everything lands in `$CLIPS_DIR/shorts/<match>/`: `timeline.txt`, `plan.json`,
`part-<n>.png`, `short.mp4`. Shorts are silent for now.

## Setup

`$CLIPS_DIR` (default `~/deadlock-clips`, mode 700) is outside of the repository and holds everything
private:

- `renderer/`: deadlock-renderer at commit `52a7bb4` with `clips/renderer/deadlock-renderer.patch` applied and
  `clips/renderer/docker-compose.override.yml` next to its compose file. Its own `.env` has the Steam login.
- `.env`, mode 600, read only by the planning step:

      SHORT_ACCOUNT=<the player's account id>
      ANTHROPIC_API_KEY=<a key from the Claude Console>

What goes to the Claude API: the timeline, so hero names, times and the match's chat, but no player names
or ids. If the model declines a request, Anthropic answers it with another of its models (`fallbacks`).
The model in use requires 30 days of data retention at Anthropic.

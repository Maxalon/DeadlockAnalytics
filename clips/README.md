# Clips

Vertical shorts from Deadlock replays, made on the server. Nothing is recorded by hand: Valve's
replay is played in the real game by [deadlock-renderer](https://github.com/deadlock-api/deadlock-renderer).

    clips/short 163161668 "skating with the Bebop"    # makes the plan and shows it
    clips/short 163161668 --render                    # renders it once you like it

1. **Timeline** (`shorts/timeline.py`): the replay as a short text. Kills, multi-kills, ults, successful
   parries, all-chat, leavers, objectives, and enemies who stay close without hurting each other.
2. **Plan** (`shorts/director.py`, `ask`): Claude finds the match's vibe and returns title, clips and the few
   captions it needs. 15 to 25 s is the aim. Messages named in the plan are shown as the game's chat.
3. **Check** (`shorts/check.py`): every time and event has to be in the timeline, named heroes have to be
   part of what is shown, a clip may not wait for more than a second or two before, between or after its events
   (a slow answer is a clip of its own), and there has to be time to read every message. What fails goes back to Claude,
   and a plan that stays wrong is never rendered. An edited `plan.json` is checked again before rendering.
4. **Film** (`shorts/film.py`, `film.sh`): one clip each at 1080x1920. The camera keeps one height: the game's own
   snaps up and down when the player crouches, and refilming can't mend that.
5. **Look and mend** (`shorts/inspect.py`, `shorts/mend.py`): every frame is compared with the ones before it.
   Where a clip shows an old picture again or hitches for up to a fortieth of a second, those frames are worked
   out from their neighbours (`shorts/between.py`). Longer moments are filmed again and put in, unless they would
   flash there. A clip that stays broken is never used. `part-<n>.png` shows 24 consecutive frames of each new clip.
6. **Sound** (`shorts/sound.py`): the same moments played once more in real time at 320x568, since sound can't be
   recorded at 2 frames a second. 30 frames a second is what this server keeps up with. Where a frame is late anyway,
   the renderer cuts that time out of the sound and blends over the cut. What was recorded is kept in
   `renderer/output/short-<match>/sound/`.
7. **Cut**: the clips in one video, with captions at the top and the chat at the bottom (`shorts/chat.py`). The
   chat is drawn from the replay's messages in the style of the game's own. That one isn't filmed, since it shows
   the players' Steam names and everything anybody typed. The sound goes over from clip to clip, quiet clips
   are brought up, and the whole is levelled to -14 LUFS.

Footage that was looked at stays in `renderer/output/short-<match>/`, named by its ticks. Changing words in
`plan.json` or cutting a clip shorter therefore takes a minute or two and films nothing. Delete that folder after
changing how is filmed (size, camera, frame rate).

The renderer is patched for a slow GPU. The game waits only about 0.2 s for a frame to be finished, then gets
ahead and presents images it never drew into, and an old picture is filmed. `DLR_MAX_FPS` gives every frame time:
2 a second for 1080p, 0.5 for 4K. It films one frame per replay tick (64/s, played at 60), or two for screens with
120 Hz: `DLR_FILM_FPS=128 DLR_PLAYBACK_FPS=120`.

The patch also mends the sound recording for this use: the flash to the sky that ties sound to picture is found in
front of bright scenes too, and a moment without any sound no longer spoils the whole recording.

`film.sh` films any job of the renderer that way, and `publish` puts the result on the site's Clips page.

`guard.sh` keeps the renderer out of the way: it waits for, and freezes during, any other video encoding
on the server (Jellyfin). Everything lands in `$CLIPS_DIR/shorts/<match>/`: `timeline.txt`, `plan.json`,
`part-<n>.png`, `short.mp4`.

## Setup

`$CLIPS_DIR` (default `~/deadlock-clips`, mode 700) is outside of the repository and holds everything
private:

- `renderer/`: deadlock-renderer at commit `52a7bb4` with `clips/renderer/deadlock-renderer.patch` applied and
  `clips/renderer/docker-compose.override.yml` next to its compose file. Its own `.env` has the Steam login.
- `.env` with `SHORT_ACCOUNT=<the player's account id>`.

Claude Code has to be installed and signed in for the user who runs `clips/short`; the plan is made with that
login (`clips/ask`), without tools. What it gets: the timeline, so hero names, times and the match's chat, but
no player names or ids.

#!/bin/bash
# Films a job until every frame is in order: renders it, looks at every video, and films only the bad
# moments again, slower each time. Exit code 1 if some are still bad after that.
#   film.sh /jobs/short/163161668.json
# KEEP=1 starts with the videos that are there. DLR_FILM_FPS, DLR_PLAYBACK_FPS and DLR_MAX_FPS as in the
# renderer's compose file.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export CLIPS_DIR=${CLIPS_DIR:-$HOME/deadlock-clips}
job=$1 again=${1%.json}.again.json pace=${DLR_MAX_FPS:-2}
[[ $job == /jobs/*.json ]] || { echo "a job file below /jobs, as .json"; exit 2; }
look() {
  "$here/guard.sh" wait
  docker run --rm --user "$(id -u):$(id -g)" --cpus 6 --cpu-shares 256 --memory 6g -e HOME=/tmp -e DLR_FILM_FPS="${DLR_FILM_FPS:-64}" \
    -v "$CLIPS_DIR/renderer/jobs:/work/jobs" -v "$CLIPS_DIR/renderer/output:/work/output" \
    --entrypoint python deadlock-shorts -m shorts.mend "/work$job" "/work$again"
}
if [ -z "${KEEP:-}" ]; then
  rm -f "$CLIPS_DIR/renderer$again" "$CLIPS_DIR/renderer${again%.json}.places"
  TRIES=1 "$here/render.sh" "$job" || echo "some videos are missing, they come again"
fi
for round in 1 2 3 4 5 6; do
  look; code=$?
  [ $code = 3 ] || exit $code
  [ $round = 6 ] && break
  pace=$(awk "BEGIN{p=$pace*0.6; print (p<0.12 ? 0.12 : p)}")
  echo "filming the bad moments again, at most $pace frames a second"
  # Pieces the game crashed in are left out by the next look, so there is no second try of all of them.
  TRIES=1 DLR_MAX_FPS=$pace "$here/render.sh" "$again" || echo "some pieces are missing, they come again"
done
echo "still not in order"; exit 1

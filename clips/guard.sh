#!/bin/bash
# Keeps a renderer container out of everybody else's way.
#   guard.sh wait                        returns once nobody has encoded video for a while
#   guard.sh watch <container> <secs>    until it has finished (or used <secs> of running time):
#       freezes it within about a second when anything else encodes video (Jellyfin, on the
#       processor or the graphics chip), goes on once that has been over for $QUIET seconds,
#       and stops it when the server runs short of memory.
QUIET=${QUIET:-60}
own=""
# Any ffmpeg outside the renderer's own container. Every container's processes show on the host.
busy() {
  local p c
  for p in $(pgrep -x ffmpeg); do
    c=$(grep -o -m1 -E '[0-9a-f]{64}' "/proc/$p/cgroup" 2>/dev/null | head -1)
    [ -d "/proc/$p" ] && { [ -z "$own" ] || [ "$c" != "$own" ]; } && return 0
  done
  return 1
}
say() { echo "$(date +%T) $*"; }

if [ "$1" = wait ]; then
  quiet=0
  while [ $quiet -lt "$QUIET" ]; do if busy; then quiet=0; else quiet=$((quiet+1)); fi; sleep 1; done
  exit 0
fi

C=$2; left=$3; quiet=0; frozen=0; low=0
own=$(docker inspect -f '{{.Id}}' "$C") || exit 1
state() { docker inspect -f '{{.State.Status}}' "$C" 2>/dev/null; }
# Never leaves it frozen for good.
trap '[ $frozen = 1 ] && docker unpause "$C" >/dev/null 2>&1' EXIT
while :; do
  if busy; then
    quiet=0
    if [ $frozen = 0 ] && docker pause "$C" >/dev/null 2>&1; then frozen=1; say "paused: something else is encoding video"; fi
  elif [ $frozen = 1 ]; then
    quiet=$((quiet+1))
    if [ $quiet -ge "$QUIET" ]; then docker unpause "$C" >/dev/null; frozen=0; say "going on"; fi
  fi
  if [ $frozen = 0 ]; then
    [ "$(state)" = running ] || break
    left=$((left-1)); [ "$left" -gt 0 ] || { say "stopped: took too long"; docker stop -t 5 "$C" >/dev/null; exit 4; }
  fi
  A=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo); W=$(awk '/SwapFree/{print int($2/1024)}' /proc/meminfo)
  if [ "$A" -lt 900 ] || [ "$W" -lt 2500 ]; then low=$((low+1)); else low=0; fi
  if [ $low -ge 8 ]; then
    say "stopped: only $A MB memory and $W MB swap free"
    [ $frozen = 1 ] && docker unpause "$C" >/dev/null 2>&1; frozen=0; docker stop -t 5 "$C" >/dev/null; exit 3
  fi
  sleep 1
done
say "finished: $(docker inspect -f 'exit code {{.State.ExitCode}}' "$C")"

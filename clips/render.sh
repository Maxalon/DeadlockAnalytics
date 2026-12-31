#!/bin/bash
# Renders one job file (a path under /jobs), out of everybody's way, with one retry (TRIES=1: without).
#   render.sh /jobs/test/b-double-kill.yaml
here=$(cd "$(dirname "$0")" && pwd)
cd "${CLIPS_DIR:-$HOME/deadlock-clips}/renderer" || exit 1
C=deadlock-render
for try in $(seq "${TRIES:-2}"); do
  docker rm "$C" >/dev/null 2>&1
  "$here/guard.sh" wait
  docker compose run -d --no-deps -T --name "$C" renderer "$1" >/dev/null 2>&1 || exit 1
  ( while sleep 10; do docker ps -q --filter "name=^$C$" | grep -q . || break
      timeout 8 docker exec "$C" sh -c 'echo $(date +%T) $(awk "/^(anon|shmem) /{printf \"%s %d MB  \",\$1,\$2/1048576}" /sys/fs/cgroup/memory.stat) swap $(($(cat /sys/fs/cgroup/memory.swap.current)/1048576)) MB' 2>/dev/null
    done > ../memory.log ) &
  "$here/guard.sh" watch "$C" "${LIMIT_S:-18000}"
  docker logs "$C" 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | cut -c12-300 | tail -4
  [ "$(docker inspect -f '{{.State.ExitCode}}' "$C")" = 0 ] && exit 0
  echo "try $try failed, out of memory: $(docker inspect -f '{{.State.OOMKilled}}' "$C")"
done
exit 1

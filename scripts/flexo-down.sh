#!/usr/bin/env bash
# Stop the local Flexo stack that scripts/flexo-up.sh started. Each service is stopped
# by the PID its PID file records (its own process group, made by setsid), never by a
# name pattern. Idempotent: a service that is not running is skipped.
#
#   scripts/flexo-down.sh            stop the services, keep the data
#   scripts/flexo-down.sh --wipe     stop them and delete state/fuseki (the database)
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
state="${FLEXO_STATE:-$here/state}"

for name in cors sysmlv2 layer1 fuseki; do
  pidfile="$state/run/$name.pid"
  if [ ! -f "$pidfile" ]; then
    echo "$name: not running"
    continue
  fi
  pid="$(cat "$pidfile")"
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "$name: not running (stale pid $pid)"
    rm -f "$pidfile"
    continue
  fi
  # The PID is the leader of the group setsid made; signal the group, then the PID.
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 40); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.25
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
  echo "$name: stopped (pid $pid)"
done

if [ "${1:-}" = "--wipe" ]; then
  rm -rf "$state/fuseki"
  echo "deleted $state/fuseki"
fi

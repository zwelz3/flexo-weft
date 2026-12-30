#!/usr/bin/env bash
# Check that each service of the local Flexo stack answers. Exit status 0 when all do.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
state="${FLEXO_STATE:-$here/state}"
token="$(cat "$state/token" 2>/dev/null || true)"
ok=0
check() { # name url expected-code [curl args]
  local name="$1" url="$2" want="$3"; shift 3
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@" "$url")"
  if [ "$code" = "$want" ]; then echo "$name: ok ($url, $code)"; else echo "$name: FAIL ($url, $code, wanted $want)"; ok=1; fi
}
check fuseki "http://127.0.0.1:${FLEXO_FUSEKI_PORT:-9030}/ds/sparql?query=ASK%7B%7D" 200
check layer1 "http://127.0.0.1:${FLEXO_LAYER1_PORT:-9080}/orgs/${FLEXO_SYSMLV2_ORG:-sysmlv2}" 200 -H "Authorization: Bearer $token"
check sysmlv2 "http://127.0.0.1:${FLEXO_SYSMLV2_PORT:-9083}/projects" 200
check cors "http://127.0.0.1:${FLEXO_CORS_PORT:-9084}/sysmlv2/projects" 200 -H "Origin: http://127.0.0.1:8766"
exit $ok

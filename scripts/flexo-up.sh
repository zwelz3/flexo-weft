#!/usr/bin/env bash
# Start a local Flexo MMS stack without Docker: Apache Jena Fuseki (the quadstore of
# the reference compose deployment in Open-MBEE/flexo-mms-sysmlv2), the Flexo MMS
# layer 1 service, and the Flexo SysML v2 API service, each from the jars that
# scripts/fetch-images.sh extracts from their Docker images, on a JVM from conda-forge.
#
#   scripts/flexo-up.sh            start what is not running, then check health
#   scripts/flexo-up.sh --status   only report what runs
#
# Ports (override with the variables): Fuseki FLEXO_FUSEKI_PORT=9030, layer 1
# FLEXO_LAYER1_PORT=9080, SysML v2 API FLEXO_SYSMLV2_PORT=9083, and a CORS front for
# browser clients FLEXO_CORS_PORT=9084 (/sysmlv2/ and /mms/). Everything the stack
# writes is under state/ (override with FLEXO_STATE): PID files, logs, the TDB2
# database, the JWT secret and a token (state/token) minted from it. The SysML v2
# service sends that token to layer 1 for any request that carries no Authorization
# header of its own, so local clients need no token.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
state="${FLEXO_STATE:-$here/state}"
images="$here/vendor/images"
fuseki_port="${FLEXO_FUSEKI_PORT:-9030}"
layer1_port="${FLEXO_LAYER1_PORT:-9080}"
sysmlv2_port="${FLEXO_SYSMLV2_PORT:-9083}"
cors_port="${FLEXO_CORS_PORT:-9084}"
heap="${FLEXO_HEAP:-6g}"
# The SysML v2 service builds a whole commit's JSON in memory on a read of its elements.
sysmlv2_heap="${FLEXO_SYSMLV2_HEAP:-$heap}"
# The quadstore's dataset: "tdb2" (default) keeps it on disk under state/fuseki; "mem" holds
# it in memory, as the reference compose file does, and loses it when Fuseki stops. A
# mirror is rebuilt from git with `flexo-weft sync`, so "mem" suits a viewer's stack; it
# loads a large model several times faster (see README.md).
store="${FLEXO_STORE:-tdb2}"
# The IRI layer 1 mints its resources under; the seed (stack/cluster.trig) uses it.
root_context="http://layer1-service"
org="${FLEXO_SYSMLV2_ORG:-sysmlv2}"
mkdir -p "$state/logs" "$state/run"

running() { # name
  local pidfile="$state/run/$1.pid"
  [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null
}

if [ "${1:-}" = "--status" ]; then
  for name in fuseki layer1 sysmlv2 cors; do
    if running "$name"; then echo "$name: running (pid $(cat "$state/run/$name.pid"))"; else echo "$name: stopped"; fi
  done
  exit 0
fi

for name in fuseki layer1 sysmlv2; do
  if [ ! -d "$images/$name/root" ]; then
    echo "flexo-up: $images/$name is missing; run scripts/fetch-images.sh" >&2
    exit 1
  fi
done

# A JDK 21: JAVA_HOME if set, else the pixi environment of this repository.
if [ -z "${JAVA_HOME:-}" ]; then
  if [ -x "$here/.pixi/envs/default/lib/jvm/bin/java" ]; then
    export JAVA_HOME="$here/.pixi/envs/default/lib/jvm"
  elif [ -x "$here/.pixi/envs/default/bin/java" ]; then
    export JAVA_HOME="$here/.pixi/envs/default"
  else
    echo "flexo-up: no JDK; set JAVA_HOME or run 'pixi install' in $here" >&2
    exit 1
  fi
fi
java="$JAVA_HOME/bin/java"
python="${PYTHON:-python3}"

# The JWT secret, made once, and a token signed with it (HS256), with the claims of the
# token in the reference deployment's env/flexo-sysmlv2.env: user01 in super_admins.
if [ ! -s "$state/jwt-secret" ]; then
  (umask 077; "$python" -c 'import secrets; print(secrets.token_hex(32))' > "$state/jwt-secret")
fi
jwt_domain="http://flexo-mms-services"
jwt_audience="flexo-mms-audience"
(umask 077; "$python" - "$state/jwt-secret" "$jwt_domain" "$jwt_audience" > "$state/token" <<'PY'
import base64, hashlib, hmac, json, sys
secret = open(sys.argv[1]).read().strip().encode()
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
claims = {"aud": sys.argv[3], "iss": sys.argv[2], "username": "user01",
          "groups": ["super_admins"], "exp": 4102444800}
body = b64(json.dumps(claims, separators=(",", ":")).encode())
sig = b64(hmac.new(secret, f"{header}.{body}".encode(), hashlib.sha256).digest())
print(f"{header}.{body}.{sig}")
PY
)
token="$(cat "$state/token")"

wait_http() { # name url seconds [curl args...]
  local name="$1" url="$2" seconds="$3"; shift 3
  local i
  for ((i = 0; i < seconds * 2; i++)); do
    if curl -s -o /dev/null --max-time 5 "$@" "$url"; then return 0; fi
    if ! running "$name"; then
      echo "flexo-up: $name exited; see $state/logs/$name.log" >&2
      tail -20 "$state/logs/$name.log" >&2 || true
      return 1
    fi
    sleep 0.5
  done
  echo "flexo-up: $name did not answer at $url within ${seconds}s; see $state/logs/$name.log" >&2
  return 1
}

port_busy() { # port
  "$python" -c 'import socket,sys; s=socket.socket(); s.settimeout(0.5); sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)' "$1"
}

start() { # name port command...
  local name="$1" port="$2"; shift 2
  if running "$name"; then
    echo "$name: already running (pid $(cat "$state/run/$name.pid"))"
    return 0
  fi
  if port_busy "$port"; then
    echo "flexo-up: port $port is in use by another process; $name not started" >&2
    exit 1
  fi
  # setsid gives the service its own process group, so flexo-down stops it and only it.
  setsid "$@" >> "$state/logs/$name.log" 2>&1 < /dev/null &
  echo $! > "$state/run/$name.pid"
  echo "$name: started (pid $!, port $port, log $state/logs/$name.log)"
}

# 1. Fuseki 4.6.1 with the dataset /ds, on disk (TDB2) or in memory (the compose file
#    runs it in memory from cluster.trig). The seed is loaded when the dataset is new.
fresh=0
case "$store" in
  tdb2) [ -d "$state/fuseki/ds" ] || fresh=1; dataset=(--tdb2 --loc="$state/fuseki/ds") ;;
  mem) running fuseki || fresh=1; dataset=(--mem) ;;
  *) echo "flexo-up: FLEXO_STORE is tdb2 or mem, not $store" >&2; exit 2 ;;
esac
mkdir -p "$state/fuseki/base"
[ "$store" = tdb2 ] && mkdir -p "$state/fuseki/ds"
start fuseki "$fuseki_port" env FUSEKI_BASE="$state/fuseki/base" \
  "$java" -Xmx"$heap" -Dlog4j.configurationFile="$images/fuseki/root/fuseki/log4j2.properties" \
  -jar "$images/fuseki/root/fuseki/jena-fuseki-server-4.6.1.jar" \
  --localhost --port="$fuseki_port" "${dataset[@]}" --update /ds
wait_http fuseki "http://127.0.0.1:$fuseki_port/ds/sparql?query=ASK%7B%7D" 60
if [ "$fresh" -eq 1 ]; then
  curl -fsS -o /dev/null -X POST -H "Content-Type: application/trig" \
    --data-binary @"$here/stack/cluster.trig" "http://127.0.0.1:$fuseki_port/ds/data"
  echo "fuseki: loaded stack/cluster.trig"
fi

# 2. Flexo MMS layer 1 (env of the compose file's env/flexo-mms-layer1.env and
#    env/flexo-mms-jwt.env), with the secret made above.
start layer1 "$layer1_port" env \
  PORT="$layer1_port" \
  FLEXO_MMS_ROOT_CONTEXT="$root_context" \
  FLEXO_MMS_QUERY_URL="http://127.0.0.1:$fuseki_port/ds/sparql" \
  FLEXO_MMS_UPDATE_URL="http://127.0.0.1:$fuseki_port/ds/update" \
  FLEXO_MMS_GRAPH_STORE_PROTOCOL_URL="http://127.0.0.1:$fuseki_port/ds/data" \
  JWT_DOMAIN="$jwt_domain" JWT_AUDIENCE="$jwt_audience" JWT_REALM=flexo-mms \
  JWT_SECRET="$(cat "$state/jwt-secret")" \
  JAVA_HOME="$JAVA_HOME" JAVA_OPTS="-Xmx$heap -Dlogback.configurationFile=$here/stack/logback.xml" \
  "$images/layer1/root/application/bin/org.openmbee.flexo.mms.layer1" -host=127.0.0.1
wait_http layer1 "http://127.0.0.1:$layer1_port/orgs" 120 -H "Authorization: Bearer $token"

# 3. Flexo SysML v2 API (env/flexo-sysmlv2.env), forwarding to layer 1.
start sysmlv2 "$sysmlv2_port" env \
  FLEXO_HOST=127.0.0.1 FLEXO_PROTOCOL=http FLEXO_PORT="$layer1_port" \
  FLEXO_SYSMLV2_ORG="$org" FLEXO_AUTH="Bearer $token" \
  FLEXO_DEFAULT_TIMEOUT="${FLEXO_TIMEOUT:-14400}" \
  JAVA_HOME="$JAVA_HOME" JAVA_OPTS="-Xmx$sysmlv2_heap -Dlogback.configurationFile=$here/stack/logback.xml" \
  "$images/sysmlv2/root/application/bin/org.openmbee.flexo.sysmlv2" -port="$sysmlv2_port" -host=127.0.0.1
wait_http sysmlv2 "http://127.0.0.1:$sysmlv2_port/projects" 120

# 4. The org the SysML v2 service keeps its projects in (layer 1 PUT /orgs/{org}).
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $token" "http://127.0.0.1:$layer1_port/orgs/$org")"
if [ "$code" != "200" ]; then
  curl -fsS -o /dev/null -X PUT -H "Authorization: Bearer $token" -H "Content-Type: text/turtle" \
    --data-binary "<> <http://purl.org/dc/terms/title> \"SysML v2\"@en ." "http://127.0.0.1:$layer1_port/orgs/$org"
  echo "layer1: created org $org"
fi

# 5. The CORS front for browser clients such as Kotar (scripts/flexo-cors-proxy.py).
start cors "$cors_port" "$python" "$here/scripts/flexo-cors-proxy.py" --port "$cors_port" \
  --sysmlv2 "http://127.0.0.1:$sysmlv2_port" --mms "http://127.0.0.1:$layer1_port" \
  --token-file "$state/token"
wait_http cors "http://127.0.0.1:$cors_port/sysmlv2/projects" 30

# Health: each service answers.
"$here/scripts/flexo-health.sh"

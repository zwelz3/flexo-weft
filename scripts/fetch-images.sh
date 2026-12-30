#!/usr/bin/env bash
# Pull the Flexo stack's Docker images from Docker Hub without Docker and extract the
# parts the local stack runs (the service jars and the Fuseki distribution) under
# vendor/images/<name>/. Each layer's sha256 digest is checked. The image references
# pulled are written to vendor/images/<name>/image-ref.txt, and the image config
# (entrypoint, environment, working directory) to vendor/images/<name>/config.json.
#
#   scripts/fetch-images.sh [--force]
#
# Override a tag with LAYER1_TAG, SYSMLV2_TAG or FUSEKI_TAG.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest_root="$here/vendor/images"
force=0
[ "${1:-}" = "--force" ] && force=1

# name image tag keep-prefixes (space separated, relative to the image root)
images=(
  "layer1|openmbee/flexo-mms-layer1-service|${LAYER1_TAG:-v0.3.1}|application"
  "sysmlv2|openmbee/flexo-sysmlv2|${SYSMLV2_TAG:-v0.2.1}|application"
  "fuseki|atomgraph/fuseki|${FUSEKI_TAG:-4.6}|fuseki"
)

pull() { # name image tag keep
  local name="$1" image="$2" ref="$3" keep="$4"
  local dest="$dest_root/$name"
  if [ -f "$dest/image-ref.txt" ] && [ "$force" -ne 1 ]; then
    echo "$name: present ($(cat "$dest/image-ref.txt")); --force to refetch" >&2
    return 0
  fi
  local work; work="$(mktemp -d "${TMPDIR:-/tmp}/flexo-fetch.XXXXXX")"
  local registry="https://registry-1.docker.io/v2/$image"
  local token
  token="$(curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 600 --speed-time 30 --speed-limit 1000 "https://auth.docker.io/token?service=registry.docker.io&scope=repository:$image:pull" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
  local accept="application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json"
  echo "$name: fetching $image:$ref" >&2
  curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 600 --speed-time 30 --speed-limit 1000 -H "Authorization: Bearer $token" -H "Accept: $accept" "$registry/manifests/$ref" > "$work/manifest.json"
  local digest
  digest="$(python3 - "$work/manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
if "manifests" in m:
    for e in m["manifests"]:
        p = e.get("platform", {})
        if p.get("os") == "linux" and p.get("architecture") == "amd64":
            print(e["digest"]); break
PY
)"
  if [ -n "$digest" ]; then
    curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 600 --speed-time 30 --speed-limit 1000 -H "Authorization: Bearer $token" -H "Accept: $accept" "$registry/manifests/$digest" > "$work/manifest.json"
  else
    digest="sha256:$(sha256sum "$work/manifest.json" | cut -d' ' -f1)"
  fi
  local config
  config="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["config"]["digest"])' "$work/manifest.json")"
  curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 600 --speed-time 30 --speed-limit 1000 -H "Authorization: Bearer $token" "$registry/blobs/$config" > "$work/config.json"
  python3 -c 'import json,sys; [print(l["digest"]) for l in json.load(open(sys.argv[1]))["layers"]]' "$work/manifest.json" > "$work/layers.txt"
  mkdir -p "$work/root"
  local n=0 layer sum
  while read -r layer; do
    n=$((n + 1))
    curl -fsSL --retry 3 --retry-all-errors --connect-timeout 20 --max-time 600 --speed-time 30 --speed-limit 1000 -H "Authorization: Bearer $token" "$registry/blobs/$layer" -o "$work/layer.tgz"
    sum="sha256:$(sha256sum "$work/layer.tgz" | cut -d' ' -f1)"
    if [ "$sum" != "$layer" ]; then
      echo "$name: layer $n digest mismatch ($sum, expected $layer)" >&2
      exit 1
    fi
    python3 - "$work/layer.tgz" "$work/root" "$keep" <<'PY'
import os, shutil, sys, tarfile
src, root, keep = sys.argv[1], os.path.realpath(sys.argv[2]), tuple(sys.argv[3].split())
with tarfile.open(src) as tar:
    for member in tar:
        name = member.name.lstrip("./")
        if not any(name == k or name.startswith(k + "/") for k in keep):
            continue
        base, parent = os.path.basename(name), os.path.dirname(name)
        if base == ".wh..wh..opq":
            target = os.path.join(root, parent)
            if os.path.isdir(target):
                for child in os.listdir(target):
                    p = os.path.join(target, child)
                    shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
            continue
        if base.startswith(".wh."):
            target = os.path.join(root, parent, base[4:])
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target)
            elif os.path.lexists(target):
                os.remove(target)
            continue
        if member.isdev() or (member.issym() and os.path.isabs(member.linkname)):
            continue
        member.name = name
        tar.extract(member, root, filter="data")
PY
  done < "$work/layers.txt"
  rm -rf "$dest"
  mkdir -p "$dest"
  mv "$work/root" "$dest/root"
  python3 -c 'import json,sys; c=json.load(open(sys.argv[1]))["config"]; json.dump({k: c.get(k) for k in ("Entrypoint","Cmd","WorkingDir","Env","ExposedPorts")}, open(sys.argv[2],"w"), indent=2)' "$work/config.json" "$dest/config.json"
  echo "$image:$ref@$digest" > "$dest/image-ref.txt"
  rm -rf "$work"
  echo "$name: extracted to $dest ($(cat "$dest/image-ref.txt"))" >&2
}

for spec in "${images[@]}"; do
  IFS='|' read -r name image tag keep <<<"$spec"
  pull "$name" "$image" "$tag" "$keep"
done

#!/usr/bin/env bash
# Host-only helper. Caller owns review, backup, and the shared deploy lock.
set -euo pipefail
umask 077
[[ $# == 2 && $2 =~ ^[0-9a-f]{40}$ ]] || { echo 'Usage: rollout-reviewed.sh COMPOSE_FILE REVIEWED_SHA' >&2; exit 2; }
compose=$(realpath "$1")
[[ -f $compose ]] || exit 2
target=$2
cd -- "$(dirname "$compose")"
git cat-file -e "$target^{commit}"
old=$(git rev-parse HEAD)
running=$(docker inspect -f '{{.Image}}' pulse-web)
is_healthy() { [[ $(docker inspect -f '{{.State.Health.Status}}' pulse-web 2>/dev/null) == healthy ]]; }
is_healthy || { echo 'Refusing rollout without a healthy incumbent.' >&2; exit 1; }
[[ $running =~ ^sha256:[0-9a-f]{64}$ ]] || exit 2
rollback="pulse-web:rollback-${running:7:16}"
docker image tag "$running" "$rollback"
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
dc() { docker compose --project-directory "$(dirname "$compose")" -f "$compose" -f "$stage/image.yml" "$@"; }
select_image() { printf 'services:\n  web:\n    image: %s\n' "$1" > "$stage/image.yml"; }
restore_checkout() { git checkout -q -B main "$old"; }
await_image() {
    local expected=$1
    for _ in {1..40}; do
        if is_healthy && [[ $(docker inspect -f '{{.Image}}' pulse-web) == "$expected" ]]; then return 0; fi
        sleep 6
    done
    return 1
}
git checkout -q -B main "$target"
candidate="pulse-web:reviewed-${target:0:12}"
if ! bash ops/pulse/build-image.sh "$target" ||
   ! image_id=$(docker image inspect -f '{{.Id}}' "$candidate") ||
   ! revision=$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$candidate") ||
   [[ $revision != "$target" || ! $image_id =~ ^sha256:[0-9a-f]{64}$ ]]; then
    restore_checkout
    echo 'Candidate preflight failed; incumbent was not restarted.' >&2
    exit 1
fi
select_image "$candidate"
if ! dc config --quiet; then restore_checkout; exit 1; fi
if dc up -d --no-build --pull never --no-deps web && await_image "$image_id"; then
    printf 'Pulse deployed %s (%s); retained %s\n' "$target" "$image_id" "$rollback"
    exit 0
fi
echo 'Pulse candidate failed rollout; restoring captured incumbent image.' >&2
select_image "$rollback"
if dc up -d --no-build --pull never --no-deps web && await_image "$running"; then
    restore_checkout
    echo 'Pulse rollback verified; candidate not deployed.' >&2
    exit 1
fi
restore_checkout || true
echo "Pulse rollback failed health verification; recover using $rollback." >&2
exit 3

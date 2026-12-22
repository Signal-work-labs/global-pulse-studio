#!/usr/bin/env bash
# Build and smoke a candidate only; never modify the running app/container.
set -euo pipefail
umask 077
repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
rev="$(git -C "$repo" rev-parse --verify "${1:-HEAD}^{commit}")"
image="pulse-web:reviewed-${rev:0:12}"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT
# Only committed application files. This never copies deployment .env files,
# old .env backups, media, SQLite, or any other untracked deployment state.
git -C "$repo" archive "$rev" backend/app backend/requirements.txt frontend ops/pulse/Dockerfile | tar -x -C "$stage"
# Root of the staging directory stays 0700, but tracked contents must remain
# readable by the unprivileged runtime user after Docker COPY.
chmod -R a+rX "$stage/backend" "$stage/frontend" "$stage/ops"
docker build --label "org.opencontainers.image.revision=$rev" -t "$image" -f "$stage/ops/pulse/Dockerfile" "$stage"
docker run --rm --network none --entrypoint python "$image" -c \
    'import os; from app.main import app; assert os.geteuid() != 0; assert "/api/health" in app.openapi()["paths"]'
printf 'Verified candidate %s\n' "$image"

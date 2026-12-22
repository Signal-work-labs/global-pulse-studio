#!/usr/bin/env bash
# Run on a workstation: all Docker calls are faked; no server contact.
set -euo pipefail
helper="$(cd "$(dirname "$0")" && pwd)/rollout-reviewed.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export MOCK="$tmp" PATH="$tmp/bin:$PATH"
mkdir -p "$tmp/bin" "$tmp/repo/ops/pulse"
export OLD="sha256:$(printf '%064d' 1)" NEW="sha256:$(printf '%064d' 2)"
cat > "$tmp/bin/docker" <<'MOCK'
#!/bin/bash
set -eu
case "$1 $2" in
 'inspect -f')
   if [[ $3 == *Health* ]]; then echo healthy; else cat "$MOCK/current"; fi ;;
 'image tag') echo "retain $3 $4" >> "$MOCK/events" ;;
 'image inspect')
   if [[ $4 == *revision* ]]; then echo "$TARGET"; else echo "$NEW"; fi ;;
 'compose --project-directory')
   if [[ $8 == config ]]; then exit 0; fi
   [[ "${*:8}" == 'up -d --no-build --pull never --no-deps web' ]]
   if grep -q 'reviewed-' "$7"; then
     echo candidate >> "$MOCK/events"
     [[ $MODE != rollback ]] || exit 1
     echo "$NEW" > "$MOCK/current"
   else
     echo rollback >> "$MOCK/events"
     echo "$OLD" > "$MOCK/current"
   fi ;;
 *) exit 99 ;;
esac
MOCK
chmod +x "$tmp/bin/docker"
cd "$tmp/repo"
git init -q -b main
git config user.email test@example.test
git config user.name fixture
touch compose.yml
printf '#!/bin/bash\n[[ $MODE != preflight ]]\n' > ops/pulse/build-image.sh
git add .
git commit -qm baseline
base=$(git rev-parse HEAD)
git commit --allow-empty -qm candidate
export TARGET=$(git rev-parse HEAD)
for MODE in preflight rollback success; do
  export MODE
  git reset -q --hard "$base"
  echo "$OLD" > "$MOCK/current"
  : > "$MOCK/events"
  status=0
  "$helper" compose.yml "$TARGET" || status=$?
  grep -q "^retain $OLD " "$MOCK/events"
  case "$MODE" in
    preflight) [[ $status == 1 && $(wc -l < "$MOCK/events") == 1 ]] ;;
    rollback) [[ $status == 1 && $(tail -n 2 "$MOCK/events") == $'candidate\nrollback' ]] ;;
    success) [[ $status == 0 && $(cat "$MOCK/current") == "$NEW" && $(git rev-parse HEAD) == "$TARGET" ]]; continue ;;
  esac
  [[ $(cat "$MOCK/current") == "$OLD" && $(git rev-parse HEAD) == "$base" ]]
done
echo 'Pulse rollout mocked scenarios passed.'

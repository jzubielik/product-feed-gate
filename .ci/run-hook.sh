#!/bin/sh
# Runs a commit hook inside the tools image, rebuilding when its inputs change.
set -eu

root=$(git rev-parse --show-toplevel)
common=$(cd "$(git rev-parse --git-common-dir)" && pwd)
tag=$(cat "$root/.ci/Dockerfile" "$root/.ci/requirements.txt" "$root/.pre-commit-config.yaml" \
    | sha256sum | cut -c1-12)
image="$(basename "$root" | tr '[:upper:]' '[:lower:]')-tools:$tag"

if ! docker image inspect "$image" >/dev/null 2>&1; then
    docker build -q --target tools -f "$root/.ci/Dockerfile" -t "$image" "$root" >/dev/null
fi

# Same absolute paths as the host, so linked worktrees resolve their git dir.
exec docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$root:$root" -v "$common:$common" -w "$PWD" "$image" "$@"

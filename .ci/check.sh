#!/bin/sh
# Everything CI enforces. Every check runs, so one failure does not hide another.
# CI_BASE, when set, is the commit new work starts from.
set -u

failed=""
run() {
    name=$1
    shift
    "$@" || failed="$failed $name"
}

check_commits() {
    msg=$(mktemp)
    for sha in $(git rev-list --no-merges "$CI_BASE..HEAD"); do
        git log -1 --format=%B "$sha" > "$msg"
        pre-commit run --hook-stage commit-msg --commit-msg-filename "$msg" || return 1
    done
}

run hooks pre-commit run --all-files --show-diff-on-failure
run secrets gitleaks git --redact --no-banner .

if [ -n "${CI_BASE:-}" ] && git cat-file -e "${CI_BASE}^{commit}" 2>/dev/null; then
    run commits check_commits
else
    echo "check.sh: no usable CI_BASE, skipping commit message check"
fi

if [ -f .ci/stack.sh ]; then
    run stack sh .ci/stack.sh
fi

if [ -n "$failed" ]; then
    echo "check.sh: failed:$failed"
    exit 1
fi

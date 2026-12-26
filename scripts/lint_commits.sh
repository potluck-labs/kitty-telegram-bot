#!/usr/bin/env bash
# Run commitlint on every commit that HEAD adds to BASE. Merge commits pass.
# Usage: scripts/lint_commits.sh BASE HEAD
set -euo pipefail

commits=$(git rev-list --no-merges "$1..$2")
failed=0
for commit in $commits; do
  echo "Checking $(git log -1 --format='%h %s' "$commit")"
  git log -1 --format=%B "$commit" | npx --no-install commitlint || failed=1
done
exit "$failed"

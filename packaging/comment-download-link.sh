#!/usr/bin/env bash
# Posts (or updates) one PR comment per platform with a direct link to the build artifact.
# Env: GH_TOKEN REPO BRANCH PR_INPUT TARGET URL SHA RUN_URL. Skips PRs from forks.
set -euo pipefail

pr="$PR_INPUT"
if [ -z "$pr" ]; then
  pr=$(gh api -X GET "repos/$REPO/pulls" -f head="${REPO%%/*}:$BRANCH" -f state=open \
    --jq '.[0].number // empty')
fi
if ! [[ "$pr" =~ ^[0-9]+$ ]]; then
  echo "No open PR found for $BRANCH; not commenting."
  exit 0
fi

head_repo=$(gh api "repos/$REPO/pulls/$pr" --jq '.head.repo.full_name')
if [ "$head_repo" != "$REPO" ]; then
  echo "PR $pr comes from a fork; not commenting."
  exit 0
fi

if [ "$TARGET" = macos ]; then label="macOS"; else label="Windows"; fi
marker="<!-- test-download:$TARGET -->"
body="$marker
**$label test build** for \`${SHA:0:7}\`: [download]($URL) (zip, sign in to GitHub first; kept 14 days)

[Build run]($RUN_URL)"

existing=$(gh api "repos/$REPO/issues/$pr/comments?per_page=100" \
  --jq ".[] | select(.user.login == \"github-actions[bot]\" and (.body | startswith(\"$marker\"))) | .id" | head -1)
if [ -n "$existing" ]; then
  gh api -X PATCH "repos/$REPO/issues/comments/$existing" -f body="$body" > /dev/null
else
  gh api -X POST "repos/$REPO/issues/$pr/comments" -f body="$body" > /dev/null
fi
echo "Commented on PR $pr."

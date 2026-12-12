#!/usr/bin/env bash
# Land a pull request: bring it up to date with main, test, merge. Usage: scripts/land.sh <pr-number>
#
# 1. Checks out the PR branch, merges origin/main into it. On a conflict it stops with the merge
#    in progress and lists the files: resolve, commit, `git push`, then run it again.
# 2. Runs `make test` and `make lint` on the merged result. Stops on any failure (log path printed).
# 3. Pushes the branch if step 1 changed it, waits for GitHub to see it as mergeable, merges the PR
#    with a merge commit, and removes the status/owner labels from the issues it closed.
# Refuses drafts and PRs not based on main. Needs a clean working tree. Output is terse.
set -u
N=${1:?usage: scripts/land.sh <pr-number>}
cd "$(git rev-parse --show-toplevel)"
NODE_BIN=$(ls -d ~/.nvm/versions/node/*/bin 2>/dev/null | tail -1)
[ -n "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"
LOG=$(mktemp -d)/land-$N

[ -z "$(git status --porcelain)" ] || { echo "working tree not clean"; exit 1; }
read -r H BASE DRAFT < <(gh pr view "$N" --json headRefName,baseRefName,isDraft \
  --jq '"\(.headRefName) \(.baseRefName) \(.isDraft)"' 2>/dev/null) || { echo "PR#$N not found"; exit 1; }
[ "$DRAFT" = false ] || { echo "PR#$N is a draft"; exit 1; }
[ "$BASE" = main ] || { echo "PR#$N targets $BASE, not main"; exit 1; }

git fetch -q origin && git switch -q -C "$H" "origin/$H" || exit 1
before=$(git rev-parse HEAD)
if ! git merge -q --no-edit origin/main >/dev/null 2>&1; then
  echo "PR#$N CONFLICT on $H (merge in progress). Resolve, commit, push, rerun:"
  git diff --name-only --diff-filter=U; exit 2
fi

(cd src/frontend && npm install --silent >/dev/null 2>&1)
(cd src/backend && uv sync -q --inexact >/dev/null 2>&1)  # --inexact: keep installed extras (pii)
git checkout -q -- src/frontend/package-lock.json 2>/dev/null  # npm install may rewrite it
make test >"$LOG.test" 2>&1 || { echo "PR#$N TESTS FAIL ($LOG.test)"; grep -E "FAILED|Error" "$LOG.test" | head; exit 3; }
echo "PR#$N test: $(grep -E "passed|failed" "$LOG.test" | tail -1)"
make lint >"$LOG.lint" 2>&1 || { echo "PR#$N LINT FAIL ($LOG.lint)"; grep -vE "^npm|^$" "$LOG.lint" | tail -8; exit 4; }
git checkout -q -- src/frontend/package-lock.json 2>/dev/null

if [ "$(git rev-parse HEAD)" != "$before" ]; then
  git push -q origin "$H" 2>/dev/null || { echo "PR#$N push failed"; exit 5; }
  echo "PR#$N branch updated with main"
fi
for _ in $(seq 12); do
  m=$(gh pr view "$N" --json mergeable --jq .mergeable 2>/dev/null); [ "$m" != UNKNOWN ] && break; sleep 5
done
[ "$m" = MERGEABLE ] || { echo "PR#$N not mergeable on GitHub ($m)"; exit 6; }
# Right after a push GitHub may still refuse the merge: retry, and show its error if it never takes.
for _ in $(seq 6); do
  err=$(gh pr merge "$N" --merge 2>&1 >/dev/null | grep -vE "^hint|^ |event" | head -3)
  state=$(gh pr view "$N" --json state --jq .state 2>/dev/null)
  [ "$state" = MERGED ] && break
  sleep 5
done
echo "PR#$N $state"
[ "$state" = MERGED ] || { [ -n "$err" ] && echo "$err"; exit 7; }
for i in $(gh pr view "$N" --json closingIssuesReferences --jq '.closingIssuesReferences[].number' 2>/dev/null); do
  gh issue edit "$i" --remove-label status:review --remove-label status:in-progress \
    --remove-label owner:agent --remove-label owner:human >/dev/null 2>&1 && echo "#$i labels cleared"
done
git switch -q main && git pull -q --ff-only

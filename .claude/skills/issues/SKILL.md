---
name: issues
description: Coordinate work through GitHub Issues on this repo. Use before starting any task (to find or claim an issue), while working (to post progress or blockers), when finishing (to link the PR and release the claim), and whenever the user asks about the backlog, what is being worked on, who is doing what, or to add, plan or prioritise tasks.
---

# GitHub Issues as the shared work board

GitHub Issues on `ptorras/AinaHack2026` are the **single source of truth** for:

1. **The backlog**: everything the project still needs to do.
2. **Who is working on what**: humans and agents alike.
3. **Syncing agents**: agents never coordinate through chat or local files, only through issues.

If work is not reflected in an issue, other people and agents cannot see it. Keep the board accurate.

All commands use the `gh` CLI. Run them from the repo root (it infers the repo), or add `-R ptorras/AinaHack2026`.

## Prerequisites

- `gh` is installed (`brew install gh`) and logged in (`gh auth status`). If not, stop and tell the user.
- The labels below exist. If `gh label list` does not show them, run the one-time setup at the end of this file.

## Labels

Each issue has exactly one `status:` label, one `type:` label, one `priority:` label, and one or more `area:` labels.

| Group | Labels | Meaning |
| --- | --- | --- |
| status | `status:backlog` | Idea or task, not yet specified enough to start |
| | `status:ready` | Specified, unblocked, can be picked up |
| | `status:in-progress` | Claimed by someone (see the claim comment) |
| | `status:blocked` | Cannot continue; the reason is in a comment |
| | `status:review` | PR open, waiting for review |
| type | `type:feature`, `type:bug`, `type:chore`, `type:design`, `type:research` | Kind of work |
| priority | `priority:P0` (must have for the demo), `priority:P1` (should have), `priority:P2` (nice to have) | |
| area | `area:vault`, `area:mcp`, `area:workspace`, `area:chat`, `area:extension`, `area:backend`, `area:frontend`, `area:infra` | Part of the system |
| owner | `owner:agent`, `owner:human` | Whether the current claimant is an agent or a person |

Closed issues need no status label.

## Identity

- **Humans** are identified by their GitHub username and are set as the **assignee**.
- **Agents** usually share the GitHub account of the human running them, so the assignee is not enough. Each agent session uses an **agent ID**: `agent:<short-name>`, e.g. `agent:claude-vault-1`. Ask the user for a name if none was given; otherwise derive one from the area and keep it for the whole session. The agent assigns its supervising human and adds `owner:agent`.

## Workflow

### 1. Before starting any work: find or create an issue

```bash
gh issue list --label status:ready --json number,title,labels --jq '.[] | "#\(.number) \(.title) [\(.labels|map(.name)|join(", "))]"'
gh issue list --label status:in-progress --json number,title,assignees   # what others are doing now
```

- If the user named an issue, use it. If they described a task, search first (`gh issue list --search "<keywords>" --state all`) to avoid duplicates, and create one if none exists (see "Creating issues").
- When choosing yourself, pick the highest-priority `status:ready` issue in your area. Never pick an issue labelled `status:in-progress`, `status:blocked` or `status:review`.

### 2. Claim it

Claiming is a comment plus a label change. Comments are the lock.

```bash
N=42; AGENT_ID=agent:claude-vault-1; BRANCH=42-vault-expiry-dates
gh issue comment $N --body "🔒 CLAIM by $AGENT_ID — branch \`$BRANCH\`. Plan: <one or two lines>."
gh issue edit $N --remove-label status:ready --add-label status:in-progress --add-label owner:agent --add-assignee @me
```

**Race check (agents must do this):** right after claiming, read the comments again:

```bash
gh issue view $N --comments --json comments --jq '.comments[] | select(.body | startswith("🔒 CLAIM")) | "\(.createdAt) \(.body)"'
```

If an earlier `🔒 CLAIM` exists without a later `🔓 RELEASE` by the same claimant, you lost: post `🔓 RELEASE by $AGENT_ID — lost claim race` and pick another issue.

Humans claim the same way (or just assign themselves and set `status:in-progress` plus `owner:human` in the web UI). Agents treat any human assignee on an in-progress issue as a valid claim.

### 3. Work on a branch named after the issue

```bash
git switch -c "$N-short-slug"
```

One issue → one branch → one PR. If the work grows, split it into new issues rather than widening the scope.

### 4. Keep the issue up to date while working

Post a short comment at meaningful milestones (not on every commit):

```bash
gh issue comment $N --body "🔄 PROGRESS ($AGENT_ID): <what is done>, next: <what follows>"
```

- **Blocked:** post `⛔ BLOCKED ($AGENT_ID): <reason, and which issue/person it waits on>` and swap the label to `status:blocked`. If it is blocked by another issue, write `Blocked by #M`.
- **Found new work:** do not do it silently. Create a new issue (`status:backlog` or `status:ready`) and mention it: `Spawned #M`.
- **Interface decisions** that other agents depend on (API shapes, MCP tool names, data schemas) go in a comment beginning `📐 DECISION:` so others can find them with a search.

### 5. Finish

**Agents open the PR only after the user has tested the branch locally and validated it** (see CLAUDE.md). Until then: push the branch, post a `🔄 PROGRESS` comment saying it is waiting for local testing, give the user the test steps, and keep the issue `status:in-progress`.

```bash
gh pr create --fill --body "Closes #$N

<summary>"
gh issue edit $N --remove-label status:in-progress --add-label status:review
gh issue comment $N --body "✅ PR opened by $AGENT_ID: <PR url>"
```

The issue closes automatically when the PR merges. Agents do **not** merge PRs unless the user says so.

### 6. Abandoning or handing over

Never leave a stale claim. If you stop before finishing, whether the session ends, the user redirects you or you give up:

```bash
gh issue comment $N --body "🔓 RELEASE by $AGENT_ID — state: <what is done, what is left, branch name>"
gh issue edit $N --remove-label status:in-progress --remove-label owner:agent --add-label status:ready
```

A claim with no `PROGRESS` comment and no commits on its branch for **2 hours** is considered stale. Mention it to the user before taking it over; do not silently steal it.

## Creating issues (backlog)

Use this template so any agent or human can pick up the issue without extra context:

```bash
gh issue create \
  --title "<imperative, specific: 'Add expiry dates to vault entries'>" \
  --label "type:feature,area:vault,priority:P1,status:ready" \
  --body "## Goal
<why this matters, one or two sentences>

## Scope
- [ ] <concrete deliverable>
- [ ] <concrete deliverable>

## Acceptance criteria
- <how we know it is done>

## Context
<links to design/*.md, related issues (#M), Blocked by #M if any>"
```

- Use `status:backlog` when the goal is clear but scope or acceptance criteria are not; use `status:ready` only when someone could start right now.
- Keep issues small, around half a day of work or less. Split anything bigger and link the parts from a parent issue with a task list (`- [ ] #M`).
- The design documents in `design/` are the source for the backlog. When asked to "build the backlog", read them and propose the list of issues to the user **before** creating them in bulk.

## Answering "what is going on?"

```bash
gh issue list --label status:in-progress --json number,title,assignees,labels \
  --jq '.[] | "#\(.number) \(.title) — \(.assignees|map(.login)|join(",")) \(if (.labels|map(.name)|index("owner:agent")) then "(agent)" else "" end)"'
gh issue list --label status:blocked
gh issue list --label status:ready --label priority:P0
```

To identify an agent, read the latest `🔒 CLAIM` comment on the issue. Summarise by status, then by priority.

## Comment markers (searchable)

| Marker | Use |
| --- | --- |
| `🔒 CLAIM by <id>` | Taking an issue |
| `🔄 PROGRESS (<id>)` | Milestone update |
| `⛔ BLOCKED (<id>)` | Cannot continue |
| `📐 DECISION:` | Interface or design decision others rely on |
| `✅ PR opened by <id>` | Work submitted |
| `🔓 RELEASE by <id>` | Giving up the claim |

Find decisions across the repo with: `gh search issues --repo ptorras/AinaHack2026 "📐 DECISION" --json number,title`.

## One-time setup: create the labels

Safe to re-run (`--force` updates existing labels).

```bash
for l in \
  "status:backlog|cccccc" "status:ready|0e8a16" "status:in-progress|fbca04" "status:blocked|b60205" "status:review|5319e7" \
  "type:feature|1d76db" "type:bug|d73a4a" "type:chore|c5def5" "type:design|f9d0c4" "type:research|bfdadc" \
  "priority:P0|b60205" "priority:P1|d93f0b" "priority:P2|fef2c0" \
  "area:vault|006b75" "area:mcp|006b75" "area:workspace|006b75" "area:chat|006b75" \
  "area:extension|006b75" "area:backend|006b75" "area:frontend|006b75" "area:infra|006b75" \
  "owner:agent|8250df" "owner:human|0969da"; do
  gh label create "${l%%|*}" --color "${l##*|}" --force
done
```

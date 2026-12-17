# opencode-review Workflow Replacement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `.github/workflows/opencode-review.yml` with the factory-floor design (guarded automatic review plus `/opencode` on-demand re-review), adapted to this Python/FastAPI repo and without colliding with the existing `opencode.yml` and `opencode-fix.yml`.

**Architecture:** One workflow file with two jobs. `guard` decides whether a review may run (same-repo PR, non-draft, non-bot actor; for `/opencode` comments it also verifies collaborator permission and same-repo head). `review` runs the SHA-pinned opencode action with edit tools denied and posts an advisory comment. The prompt is rewritten for EthioSci's stack and AGENTS.md rules instead of factory-floor's TypeScript/RBAC rules.

**Tech Stack:** GitHub Actions YAML, `anomalyco/opencode/github` v1.2.19, `gh` CLI + `jq` in the guard, Python 3.12 repo.

**Spec:** https://github.com/tcyber925-del/factory-floor/blob/main/.github/workflows/opencode-review.yaml (fetched 2026-12-15)

## Global Constraints

- One workflow file only: `.github/workflows/opencode-review.yml`. Do not also add `.yaml`; two files with `name: opencode-review` duplicate the check.
- Advisory only: the reviewer never approves, merges, or pushes.
- Model: `opencode/deepseek-v4.1-flash-free` (the spec's model). Decision point: `opencode/mimo-v2.6-flash-free` is the model verified working in `ethioai-venture-website`; switch only if the spec model fails.
- `OPENCODE_API_KEY` must be valid before rollout. The last review run in this repo failed with `api_key_expired` (run 49560284247); if it still fails, stop and fix the secret first.
- Command taxonomy after this change: `/oc` → general agent (`opencode.yml`), `/opencode` → review (this file), `/opencode auto-fix` → fix loop (`opencode-fix.yml`).
- Do not change repo settings, except confirming "Allow GitHub Actions to create and approve pull requests" stays **off** (the review job can submit reviews with `pull-requests: write`).
- Prompt must not run the full test suite; CI gates tests, lint, and typecheck.

## Review Focus

- `/opencode auto-fix` starting both the fix loop and a review.
- A draft or fork PR consuming a review run (fork PRs get no secrets).
- The action's dirty-tree push failing with `contents: read` and replacing the findings with an error.
- Two workflows responding to the same `/opencode` issue comment.
- The prompt importing another repo's rules (npm, ULID, Warp, RBAC) instead of Ethiosci's.

---

### Task 1: Replace the workflow file

**Files:**
- Modify: `.github/workflows/opencode-review.yml` (whole file)

**Interfaces:**
- Consumes: `OPENCODE_API_KEY` repository secret; `github.token`.
- Produces: job `guard` with output `allowed`; job `review` gated on it.

- [ ] **Step 1: Write the new workflow**

Replace the file's contents with:

```yaml
name: opencode-review

on:
  pull_request:
    # `synchronize` re-reviews later pushes. `reopened`/`ready_for_review` were
    # dropped upstream because they repeat an already-reviewed diff; ask for a
    # re-review explicitly with `/opencode`.
    types: [opened, synchronize]
  # On-demand re-review: comment `/opencode` on any PR, including a merged one.
  issue_comment:
    types: [created]

jobs:
  # Decides whether the review may run, so the review job needs no status-check
  # function (which would defeat `cancel-in-progress`).
  guard:
    if: >-
      github.event_name == 'pull_request' ||
      (github.event_name == 'issue_comment' &&
       github.event.issue.pull_request &&
       github.event.sender.type != 'Bot' &&
       contains(toJSON(github.event.comment.body), '/opencode'))
    runs-on: ubuntu-latest
    outputs:
      allowed: ${{ steps.resolve.outputs.allowed }}
    permissions:
      pull-requests: read
    steps:
      - id: resolve
        env:
          GH_TOKEN: ${{ github.token }}
          EVENT: ${{ github.event_name }}
          ACTOR_TYPE: ${{ github.event.sender.type }}
          HEAD_REPO: ${{ github.event.pull_request.head.repo.full_name }}
          DRAFT: ${{ github.event.pull_request.draft }}
          PR_NUMBER: ${{ github.event.pull_request.number || github.event.issue.number }}
          ACTOR: ${{ github.event.comment.user.login }}
          BODY: ${{ github.event.comment.body }}
        run: |
          set -u
          deny() { echo "allowed=false" >> "$GITHUB_OUTPUT"; echo "$1"; exit 0; }
          allow() { echo "allowed=true" >> "$GITHUB_OUTPUT"; }

          if [ "$EVENT" = "pull_request" ]; then
            [ "$ACTOR_TYPE" != "Bot" ] || deny "bot actor"
            [ "$HEAD_REPO" = "${{ github.repository }}" ] || deny "fork PR"
            [ "$DRAFT" = "true" ] && deny "draft PR"
            allow
            exit 0
          fi

          # Token match, case-insensitive. `/oc` is deliberately unsupported.
          grep -qiE '(^|[[:space:]"`])/opencode([[:space:]"`]|[.,!?;:]|$)' <<< "$BODY" \
            || deny "no /opencode command"

          # `/opencode auto-fix` belongs to opencode-fix.yml.
          grep -qiE '/opencode[[:space:]]+auto-fix' <<< "$BODY" \
            && deny "auto-fix handled by opencode-fix.yml"

          # A 404 means "not a collaborator"; anything else is a real failure.
          if ! perm_json=$(gh api "repos/${{ github.repository }}/collaborators/$ACTOR/permission" 2>&1); then
            case "$perm_json" in
              *"Not Found"*|*404*) deny "not a collaborator" ;;
              *) echo "permission lookup failed: $perm_json" >&2; exit 1 ;;
            esac
          fi
          perm=$(printf '%s' "$perm_json" | jq -r '.permission // "none"')
          case "$perm" in admin|write) ;; *) deny "permission $perm" ;; esac

          head=$(gh api "repos/${{ github.repository }}/pulls/$PR_NUMBER" --jq '.head.repo.full_name') \
            || { echo "PR lookup failed for #$PR_NUMBER" >&2; exit 1; }
          [ "$head" = "${{ github.repository }}" ] || deny "fork PR"
          allow

  review:
    needs: guard
    if: needs.guard.outputs.allowed == 'true'
    runs-on: ubuntu-latest
    # Free-tier models spend most of a review waiting on inference; a large or
    # stacked diff needs far more than 25 minutes.
    timeout-minutes: 90
    concurrency:
      group: opencode-review-${{ github.event.pull_request.number || github.event.issue.number }}
      cancel-in-progress: true
    # No `id-token: write`: the action must not mint an App token.
    # `contents: read` blocks pushes. `pull-requests: write` is required even
    # though the action posts via issues.createComment: commenting on a PR
    # thread needs it. `issues: write` covers that POST.
    permissions:
      contents: read
      pull-requests: write
      issues: write
    steps:
      # Credentials must persist: with `use_github_token` the action skips its
      # own configureGit, so its `git fetch origin <branch>` needs them.
      - name: Checkout repository
        uses: actions/checkout@v7
        with:
          persist-credentials: true
      - name: Run OpenCode review
        uses: anomalyco/opencode/github@77fc88c8ade8e5a620ebbe1197f3a572d29ae91a # github-v1.2.19
        env:
          OPENCODE_API_KEY: ${{ secrets.OPENCODE_API_KEY }}
          GITHUB_TOKEN: ${{ github.token }}
          # `edit` covers edit/write/apply_patch/multiedit. `bash` stays allowed
          # because the review needs `git diff`; `contents: read` makes any
          # dirty-tree push fail harmlessly instead of landing on the branch.
          OPENCODE_CONFIG_CONTENT: |
            {"permission": {"edit": "deny"}}
        with:
          use_github_token: true
          model: opencode/deepseek-v4.1-flash-free
          prompt: |
            Review this pull request as an advisory reviewer: report findings only —
            do not edit code, push commits, or submit formal approvals.
            Read AGENTS.md first and check the change against this repository's rules:
            - Python 3.12+, async everywhere (asyncpg, httpx); flag blocking calls in async paths.
            - The product is EthioSci; subjects are biology, chemistry, physics, mathematics (Grades 7-12).
            - Never log secrets, API keys, or student PII. SECRET_KEY/JWT_SECRET defaults must stay fatal at startup.
            - Graph nodes use structlog, not stdlib logging.
            - Telegram replies stay under 4096 characters (use _reply_long).
            - Curriculum retrieval filters by grade_level, not topic (PDF chunks lack topic metadata).
            - send_email() returns False silently when email_host is unset; callers must check it.
            - Weak-topic detection runs after gamification and before session.commit().
            - Tests must not require Redis or a live LLM (rate limiting is disabled in tests).
            - No unapproved dependencies.
            Then check for code quality issues and potential bugs.
            Cite file paths for each finding, ordered by severity. If nothing needs attention, say so briefly.

            Work from the diff and targeted file reads only. Do not run the full test
            suite, typecheck, or lint: CI already gates those. If a test is needed to
            reason about a change, run only that file: `pytest tests/<file> -q`.
```

- [ ] **Step 2: Validate the YAML**

Run: `pre-commit run check-yaml --files .github/workflows/opencode-review.yml`
Expected: PASS (`check-yaml` is already configured in this repo).

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/opencode-review.yml
git commit -m "ci(review): adopt factory-floor guarded review workflow"
```

---

### Task 2: Remove the `/opencode` command overlap

`opencode.yml` currently also matches `/opencode` issue comments, so one comment would start both the general agent and the review. `opencode-fix.yml` matches `/opencode auto-fix`.

**Files:**
- Modify: `.github/workflows/opencode.yml` (`jobs.opencode.if`)

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: command taxonomy `/oc` → agent, `/opencode` → review, `/opencode auto-fix` → fix.

- [ ] **Step 1: Narrow the trigger condition**

Replace the `if:` block with:

```yaml
    if: |
      (github.event_name == 'pull_request_review_comment' &&
       !contains(github.event.comment.body, 'auto-fix') &&
       (contains(github.event.comment.body, ' /oc') ||
        startsWith(github.event.comment.body, '/oc') ||
        contains(github.event.comment.body, ' /opencode') ||
        startsWith(github.event.comment.body, '/opencode'))) ||
      (github.event_name == 'issue_comment' &&
       !contains(github.event.comment.body, 'auto-fix') &&
       (contains(github.event.comment.body, ' /oc') ||
        startsWith(github.event.comment.body, '/oc')))
```

Rationale: inline review comments keep both commands; top-level issue comments reserve `/opencode` for the review workflow, and `auto-fix` for the fix workflow.

- [ ] **Step 2: Validate and commit**

```bash
pre-commit run check-yaml --files .github/workflows/opencode.yml
git add .github/workflows/opencode.yml
git commit -m "ci(opencode): reserve /opencode for review, keep /oc for the agent"
```

---

### Task 3: End-to-end test via the workflow PR

Workflow changes do take effect for `pull_request` events on the PR that carries them (GitHub runs the merge ref), so the automatic path can be tested before merge. The `issue_comment` path (`/opencode`) only reads the default branch, so those checks happen in Task 4 after merge.

**Files:**
- Modify: `README.md` (one throwaway line, reverted before merge)

**Interfaces:**
- Consumes: the workflows from Tasks 1-2; the `OPENCODE_API_KEY` secret.
- Produces: evidence that the automatic path, draft guard, and API key work.

- [ ] **Step 1: Push a branch with the workflow changes and open a draft PR**

```bash
git checkout -b ci/opencode-review-workflow
printf '\n<!-- workflow test -->\n' >> README.md
git commit -am "test: trigger opencode review workflow"
git push -u origin ci/opencode-review-workflow
gh pr create --draft --title "ci: adopt factory-floor review workflow" \
  --body "Replaces the review workflow; see docs/superpowers/plans/2026-12-15-opencode-review-workflow.md"
```

- [ ] **Step 2: Verify the draft guard**

Run: `gh run list --workflow opencode-review --branch ci/opencode-review-workflow`
Expected: `guard` runs and outputs `allowed=false` ("draft PR"); no `review` job.

- [ ] **Step 3: Mark ready and verify the automatic review**

```bash
gh pr ready
```

Wait for the `opencode-review` run, then:
Run: `gh run view <run-id> --log`
Expected: `guard` allows; `review` posts one advisory comment. If the log shows `api_key_expired`, stop the rollout and fix the secret first.

- [ ] **Step 4: Revert the throwaway README line**

```bash
git checkout main -- README.md
git commit -am "chore: revert workflow test line"
git push
```

---

### Task 4: Merge, verify the comment paths, roll back if needed

**Files:** none.

- [ ] **Step 1: Merge the PR**

```bash
gh pr merge <pr-number> --merge --delete-branch
```

- [ ] **Step 2: Verify on-demand re-review on an existing PR**

```bash
gh pr comment 76 --body "/opencode"
```

Expected: one new `opencode-review` run with `allowed=true` on PR #76.

- [ ] **Step 3: Verify the auto-fix exclusion**

```bash
gh pr comment 76 --body "/opencode auto-fix"
```

Expected: `guard` outputs `allowed=false` ("auto-fix handled by opencode-fix.yml"); no review run (the fix workflow may start its own job).

- [ ] **Step 4: Verify the agent command still works**

```bash
gh pr comment 76 --body "/oc summarize this PR"
```

Expected: the `opencode` workflow (Task 2) starts; `opencode-review` does not.

- [ ] **Step 5: Rollback if needed**

```bash
git revert <merge-commit-sha> && git push origin main
```

The previous workflow content remains in history at `0def191` (canonical upstream config) and `16e07d6` (aligned config), so `git checkout <sha> -- .github/workflows/opencode-review.yml` restores either version.

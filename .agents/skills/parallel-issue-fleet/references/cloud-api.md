# OpenHands Cloud API — fleet endpoints

Verified against `https://app.all-hands.dev` on 2026-11-22, agent-server `1.62.0-python`.

## Authentication

Every request carries the account API key:

```
X-Session-API-Key: $OPENHANDS_API_KEY
```

The app server also accepts `Authorization: Bearer $OPENHANDS_API_KEY` (verified 2026-12-09 on
`GET /api/v1/users/me`). The Factory Floor `openhands` harness sends both headers on every
app-server call; the fleet scripts send only the session key.

The coordinator's sandbox already holds `OPENHANDS_API_KEY`, `GITHUB_TOKEN`, and
`OH_GIT_CREDENTIAL_ACCESS_TOKEN_GITHUB` as secrets. No extra credential plumbing is needed to
drive the fleet from inside a conversation.

Note the naming collision: the same header name is used with a **per-sandbox**
`session_api_key` when calling an agent-server directly. Those keys are not interchangeable.
Cloud rejects a sandbox key; an agent-server rejects the account key.

## Launch a worker

```
POST /api/v1/app-conversations
```

```json
{
  "initial_message": {
    "role": "user",
    "content": [{"type": "text", "text": "<self-contained brief>"}],
    "run": true
  },
  "selected_repository": "owner/name",
  "selected_branch": "main",
  "title": "issue #101: document-parsing",
  "trigger": "openhands_api"
}
```

Returns a **start task**, not a conversation:

```json
{"id": "<start_task_id>", "status": "WORKING", "app_conversation_id": null, "sandbox_id": null}
```

The conversation id and sandbox id appear only after provisioning. Poll for them.

Useful request fields: `selected_repository`, `selected_branch`, `additional_repositories`,
`require_all`, `title`, `llm_model`, `agent_profile_id`, `plugins`, `secrets`, `tags`,
`parent_conversation_id`, `agent_type`.

`selected_branch` selects the base the worker clones onto. It does not create a branch.

## Poll a start task

```
GET /api/v1/app-conversations/start-tasks?ids=<start_task_id>
```

Returns a **bare JSON array** (not wrapped in `items`). Each row carries `status`, `detail`,
`app_conversation_id`, `sandbox_id`, `agent_server_url`.

Statuses observed: `WORKING`, `ERROR`. Treat `ERROR`, `FAILED`, `CANCELLED`, `COMPLETED`,
`FINISHED` as terminal.

## Read conversations

```
GET /api/v1/app-conversations?ids=<id>            # one or more, wrapped in items
GET /api/v1/app-conversations/search?limit=40     # recent, wrapped in items
GET /api/v1/app-conversations/count
```

Each conversation exposes `id`, `title`, `sandbox_id`, `status`, `created_at`, `updated_at`.

`sandbox_id` is the isolation check. Compare it across workers.

## Read conversation events

```
GET /api/v1/conversation/{id}/events/search
```

Documented V1 shape (not re-verified live here): the body is `{"events": [...]}`, and a bare
array or an `items` envelope is also accepted. `ActionEvent` rows carry `id`, `tool_call_id`, and
`action.command`; `ObservationEvent` rows carry `action_id`, `tool_call_id`, and
`observation.stdout`/`stderr`/`exit_code`. The Factory Floor harness pairs them by id to recover
the test command output. A non-2xx response only degrades `TEST_OUTPUT`; the run still returns its
other evidence.

## Inspect work

```
GET /api/v1/app-conversations/{id}/git/changes                    # whole changeset
GET /api/v1/app-conversations/{id}/git/diff?path=<file>[&ref=]    # one file
GET /api/v1/app-conversations/{id}/files
GET /api/v1/app-conversations/{id}/file?file_path=<path>
GET /api/v1/app-conversations/{id}/download
```

`git/changes` takes no required parameters and returns the whole changeset as
`[{status, path}, ...]`. This is the review primitive.

`git/diff` **requires** `path`; omitting it returns 422 with
`loc: ["query","path"], msg: "Field required"`. Optional `ref` diffs against a ref, and
optional `repository` picks a non-primary repo by folder name.

Both returned **404** (`Conversation ... is not reachable`) when the conversation's sandbox was
stopped. Treat 404 as "no live workspace", not "no changes".

**`git/diff` also returns 502** with an HTML page from `down.app.all-hands.dev` — observed
2026-11-22 on two separate conversations, persistent across retries, while `git/changes` on the
same conversation answered normally. It is server-side, not a bad `path`. `fleet.py diff --path`
degrades to `git/changes` on any 5xx: exit 0, `degraded: true`, `changes` filtered to the file,
`all_changes` carrying the full listing. Re-check whether this still reproduces before relying on
`git/diff` for file contents.

## Message a worker

```
POST /api/v1/app-conversations/{id}/send-message
```

```json
{"role": "user", "content": [{"type": "text", "text": "..."}], "run": true}
```

`role` is constrained to `"user"`. `run` defaults to `true`.

A message to a **busy** conversation can hold the request open indefinitely; an observed call
to a running conversation returned no HTTP response within 15s. For busy workers use the queue:

```
POST /api/v1/conversations/{id}/pending-messages
```

## Lifecycle

```
PATCH  /api/v1/app-conversations/{id}
DELETE /api/v1/app-conversations/{id}
POST   /api/v1/app-conversations/{id}/switch_profile
POST   /api/v1/app-conversations/{id}/switch_acp_model
```

`DELETE` returned 200 and removed the sandbox for an own-sandbox conversation. Cloud has no
per-conversation worktree. For a shared-sandbox worker it was observed to remove only the
conversation, but that behavior is unverified for the fallback era; if the endpoint tears down
the sandbox, it would destroy the other workers' worktrees, so verify before relying on it.
Remove the fallback worktree yourself. **Branches are not deleted.**

## Failures worth recognising

| Symptom | Meaning |
|---|---|
| `status: "ERROR"`, `detail: "Usage limit reached..."`, `app_conversation_id: null` | No quota. Nothing was created. |
| `405` on `GET /api/conversations/{id}/children` | Children do not exist on Cloud |
| `422` with `loc: ["query","path"]` on `git/diff` | `path` is required; use `git/changes` for the whole set |
| `502` HTML page on `git/diff` | Server-side outage on that endpoint; `git/changes` still works. `fleet.py` degrades automatically |
| `404` `Conversation ... is not reachable` | Sandbox stopped or id wrong |
| `000` / no response on `send-message` | Worker busy; queue with `pending-messages` |

A launch returning `status: "WORKING"` is **not** success. Quota failures appear as `WORKING`
first and become `ERROR` seconds later. Always poll the start task before reporting a worker as
running.

## Sandbox lookup

`GET /api/v1/sandboxes?id=<sandbox_id>` returns an `items`-wrapped list (or a bare row); the script
reads it through `items_of`. This lookup uses the account key, while the agent-server bash call
below uses the sandbox's `session_api_key`, though both send the same `X-Session-API-Key` header.
Read `exposed_urls` for the entry named `AGENT_SERVER` (its `url`) and `session_api_key`.

## Agent-server endpoints (different host, different key)

These exist inside a sandbox and require that sandbox's `session_api_key`:

```
POST /api/conversations/{id}/children     # isolation: "worktree" | "shared"
POST /api/conversations/{id}/fork
POST /api/bash/execute_bash_command       # {"command": "...", "timeout": 120}; X-Session-API-Key
```

Worktree children were verified working from a repo-backed parent: the child received
`isolation: "worktree"` and a directory under `/tmp/conversation-worktrees/<child-id>/<repo>`,
on branch `openhands/<child-uuid>`.

Two traps:

- The base is the **remote default branch**, not the parent's HEAD. A parent on
  `feat/x @ 060d901` produced a child at `main @ 58fc7fc`, twice.
- The worktree root defaults to `/tmp`, a different device from `/workspace`. Worktrees there
  do not survive a restart.

A parent whose workspace has no commit silently receives `isolation: "shared"` instead. Always
read the returned `isolation` field.

**Direct `POST /api/conversations` with `worktree: true` also works** (verified 2026-11-22): two
concurrent conversations in one sandbox produced two worktrees on two branches with independent
writes, `main` untouched. But those conversations carry **no LLM credentials** —
`GET /api/settings` reports `llm_api_key_is_set: false`, and
`GET /api/keys/llm/managed/current` (authenticated with the *sandbox* session key) mints an `sk-…`
token that 403s on every model. Cloud injects credentials at launch, and direct calls bypass it.
So this path is only usable if you supply your own key via `agent_settings.llm`.

Use agent-server worktrees only on Agent Canvas, or when you bring your own LLM key. On direct
Cloud with Cloud-managed models, create the worktree yourself with `git worktree add` and attach a
conversation to it — that keeps working credentials and costs no quota.

## Sandbox reuse and the daily cap

The daily limit counts **sandboxes created**, not conversations (`429` with
`{"code":"daily_sandbox_limit_reached","limit":20}`). Deleting sandboxes does **not** refund it.

Both of these work at a fully exhausted quota:

```
POST /api/v1/sandboxes/{id}/resume                       # 200, RUNNING in ~30s
POST /api/v1/app-conversations {"sandbox_id": "<id>"}    # 200, no quota consumed
```

`resume` sits in `STARTING` for roughly 25 seconds, so poll for at least 30 before concluding it
failed. An attached conversation is pinned to `working_dir: /workspace/project`; the Cloud schema
has no `worktree` field and `PATCH /api/conversations/{id}` accepts only
`title|tags|max_budget_per_run`. Isolation therefore has to come from `git worktree add` plus an
explicit `cd` in the brief.

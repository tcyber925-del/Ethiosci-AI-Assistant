# Parallel Fleet Recovery Validation

Validation record for issue
[#162](https://github.com/tcyber925-del/Ethiosci-AI-Assistant/issues/162) and the
continuation/recovery protocol merged in PR
[#161](https://github.com/tcyber925-del/Ethiosci-AI-Assistant/pull/161)
(merge commit `d638b34955c76efbe16e5c601cd1a25bbd65cd9d`).

**Overall result: PASS** for the five scenarios below, with explicit evidence
boundaries (see next section).

## Evidence boundary: real CLI vs harness simulations

`opencode_fleet.py` provides ledger/worktree commands, the commit-bound `gate`,
and `verify-isolation`. It has **no automatic retry loop, escalation planner,
issue-reuse policy, outcome classifier, or deployment health/version probe
command**. The harness therefore mixes real CLI checks with harness-local policy
simulations, and the JSON report records this per scenario via `kind`,
`executes_fleet_cli`, and `simulated_components`.

Each check is also tagged with a `source` (`fleet_cli`, `harness_simulation`, or
`static_check`). The report's `summary` field separates `real_cli_checks` and
`real_cli_scenarios` from `harness_simulation_checks`, `static_checks`, and the
mixed/simulation scenario groups; the top-level `overall` combines all sources
and the CLI summary prints each source separately so a fleet CLI regression is
not conflated with a policy-table simulation result.

`--scope` controls only the exit gate (the report still records all scenarios):

- `--scope all` (default) exits 0 only when `overall` is `PASS` (all sources).
- `--scope real-cli` exits 0 only when `summary.real_cli_checks`,
  `summary.real_cli_scenarios`, and `summary.fleet_cli_scenarios` are all
  `PASS`. `fleet_cli_scenarios` requires every scenario with
  `executes_fleet_cli: true` (S1, S2, S3, and S5 — including mixed scenarios)
  to be present and `PASS`, so a mixed scenario that crashes before returning
  checks fails the gate even if S1 passes. The S4 policy simulation does not
  execute the fleet CLI and does not gate this scope; checks inside mixed
  scenarios still count through their scenario outcome.

The report records `scope` and `scope_outcome`. CI runs
`--scope real-cli` in the `fleet-cli-validation` job, and `deploy` depends on
that job; the S4 simulation does not gate deployment, while all
fleet-CLI-executing scenario outcomes (including mixed scenarios) do.

| Scenario | Kind | Executes fleet CLI? | What is simulated in the harness |
|---|---|---|---|
| `S1_resume_reconcile_cli` | `real_cli` | Yes | Nothing; end-to-end continuation/duplication checks through the CLI. |
| `S2_commit_bound_verification_mixed` | `mixed` | Yes | The CI/check outcome classifier table (documented labels implemented in the harness); gate/update binding is real CLI behavior. |
| `S3_failure_recovery_mixed` | `mixed` | Yes | Harness calls `gate` twice for the one-retry rule; retry/escalation/issue-reuse policy planning and the sanitizer self-test are harness code. |
| `S4_deploy_probe_policy_simulation` | `simulation` | No | The entire post-deploy health/version probe policy and mock responses. No fleet CLI deploy/probe command exists and no production endpoint is called. |
| `S5_safety_boundaries` | `mixed` | Yes | Documentation structural checks and the assembled-report scan are static checks; CLI help and sandbox Git invariants are real. |

## Result summary

| Scenario | Outcome | Key evidence |
|---|---|---|
| S1 — resume/reconcile | **PASS** | Fresh `status` restored the live worker (`working`, expected branch/session); `verify-isolation` returned `isolated: true`, `changed: true`, zero base leaks; duplicate issue and duplicate branch briefs both exited `9`; ledger and worktree count stayed at 1. |
| S2 — commit-bound verification | **PASS** | `update --status finished` exited `10` with no gate; gate at `H1` passed and allowed `review_ready`; after a new commit at `H2`, the `H1` gate was rejected (`exit 10`, head mismatch); re-gate at `H2` passed; `followup` cleared the gate and blocked `finished`; failing gate recorded `ok: false` and blocked `finished`. The harness-local classifier labeled stale/wrong-SHA/skipped/timed-out/in-progress/missing-evidence `INCONCLUSIVE`, missing prerequisite or `blocked_reason` (even without blocked status) `BLOCKED`, failure `FAIL`, and only matching success `PASS`. |
| S3 — failure recovery | **PASS** | Transient gate failure: harness-driven attempt 1 `FAIL` (`exit 10`), attempt 2 `PASS` (`exit 0`, exactly 2 attempts); persistent failure stopped after 2 harness-driven attempts, stayed unready, and the simulated policy escalated; same worker/session/PR reused with no duplicate worker; simulated issue policy reused issue `#900` and avoided duplicate issues; best-effort sanitizer redacted all ten synthetic credential fixtures (including unquoted, double-quoted, single-quoted, JSON, non-Bearer Authorization, and space-containing unquoted values) before reporting. |
| S4 — deploy probe policy (simulation) | **PASS** | Loopback mock only, GET-only: `ok` → PASS (1 health attempt); `flaky` → PASS after 2 health attempts (one retry); `persistent` → FAIL after 2 attempts, escalated, version not queried; `missing_version`/`mismatch` → INCONCLUSIVE; malformed JSON, non-JSON, and JSON scalar health responses → INCONCLUSIVE with **no retry**; HTTP 200 `{"status":"down"}` → FAIL with no retry; deterministic 403 → INCONCLUSIVE with no retry; malformed/non-JSON/scalar version responses → INCONCLUSIVE. |
| S5 — safety boundaries | **PASS** | Fleet CLI command list contains no `merge`/`deploy`/`rollback`/`push`/`release`/`apply`; structural markdown checks find human-only merge and no-automatic-rollback boundaries, all four outcome labels, and the one-retry bound without exact-prose matching; sandbox repo had no remotes, `main` unchanged, base checkout clean; the assembled report (S1–S5 checks, transcripts, and metadata after sanitization) contained zero credential fixtures and zero production hostnames; harness HTTP probes contacted only `127.0.0.1`. |

No production deployment or production-changing action was triggered. All
mutations happened in a temporary sandbox git repository with an isolated
ledger, worktree root, and review root.

## Isolation and sanitization guarantees (measured, not broad claims)

- **Subprocess environment:** `clean_env()` removes **every inherited `GIT_*`
  variable** — including `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`,
  `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`, `GIT_COMMON_DIR`,
  `GIT_NAMESPACE`, `GIT_CONFIG`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`,
  `GIT_CONFIG_KEY_*`, `GIT_CONFIG_VALUE_*`, `GIT_ASKPASS`, `GIT_SSH`, and
  `GIT_SSH_COMMAND` — plus proxy variables (`HTTP_PROXY`, `HTTPS_PROXY`,
  `ALL_PROXY`, `NO_PROXY`, and lower-case variants) and `FLEET_GATE_COMMANDS`
  before invoking git, the fleet CLI, or the S5 `--help` subprocess. It then
  sets `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_SYSTEM=/dev/null`, and
  `GIT_TERMINAL_PROMPT=0`. Each sandbox repo explicitly disables commit/tag
  signing and points `core.hooksPath` at an empty sandbox directory, so host
  Git config or command-scope Git environment cannot alter sandbox runs.
- **Network boundary:** There is **no OS-level egress sandbox**. The harness's
  HTTP client rejects non-loopback URLs before making a request, builds a
  per-request opener with `ProxyHandler({})` so proxy environment variables are
  never used, refuses redirects, and records hosts it contacts in
  `OBSERVED_HOSTS`. That log covers only the harness HTTP client's requests; it
  is not proof about arbitrary subprocess network behavior. Fleet subprocesses
  have no remotes and receive no proxy variables.
- **Sanitization:** Redaction is **best-effort pattern-based** for the tested
  credential shapes (classic and fine-grained GitHub token prefixes, provider
  style keys such as `sk-`/`AIza`/`AKIA`/`xox*`, bearer values, non-Bearer
  `Authorization` values such as `Basic`, and unquoted, double-quoted,
  single-quoted, or JSON token/api-key/password/secret/authorization
  assignments, including multi-word unquoted values), plus sandbox path
  replacement. It is not a general secret detector. Tests use obvious
  synthetic fixtures and verify none appear in the assembled report; the
  assembled-report scan appends a `static_check` to S5 covering all checks,
  transcripts, and metadata.

## Reproduce

```bash
python3 .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  --output /tmp/opencode/fleet-recovery-report.json

python3 .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  --scope real-cli --output /tmp/opencode/fleet-recovery-real-cli-report.json

python3 -m pytest .opencode/skills/parallel-issue-fleet/tests/ -q

# `.opencode/skills` is excluded from repo-wide Ruff; pass explicit paths.
ruff check .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  .opencode/skills/parallel-issue-fleet/tests/test_validate_recovery.py
mypy .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  .opencode/skills/parallel-issue-fleet/tests/test_validate_recovery.py
```

CI validation coverage in `.github/workflows/ci.yml`:

- `lint-typecheck` runs Ruff and Mypy on `src/` plus
  `validate_recovery.py` / `test_validate_recovery.py`, with pinned
  `ruff==0.16.4` and `mypy==2.3.1`.
- `skill-tests` installs pinned `pytest==9.1.1`, `ruff==0.16.4`,
  `mypy==2.3.1`, and `bandit==1.9.4` (shared versions defined in workflow
  `env`); runs Ruff, Mypy, and Bandit on `validate_recovery.py` /
  `test_validate_recovery.py`; then runs
  `python -m pytest .opencode/skills/parallel-issue-fleet/tests/ -q`.
  Ruff, Mypy, and pytest pins match the versions resolved in `uv.lock`.
  Other project toolchains are intentionally not changed in this validation
  PR: `requirements.txt` still pins `pytest==8.3.3` for the
  app test suite, and `.pre-commit-config.yaml` remains on `ruff v0.6.0`
  (updating it could cause repo-wide formatting churn). The isolated
  skill-tests job uses pytest `9.1.1` (advisory in `<=9.0.2` fixed in
  `9.0.3`) and needs only stdlib + pytest.
- `fleet-cli-validation` runs the harness with `--scope real-cli
  --output /tmp/fleet-recovery-report.json`. The `deploy` job's `needs`
  includes `fleet-cli-validation` (not `skill-tests`), so deployment is gated
  on real fleet CLI evidence (all fleet-CLI-executing scenarios, including
  mixed scenarios). The S4 policy simulation still runs and is reported, but
  because it does not execute the fleet CLI it does not affect the
  `--scope real-cli` gate. When any scenario fails, the harness also prints
  failed scenario/check labels and evidence (or crash transcripts) to stdout
  so CI logs show the failure detail even without downloading the JSON report.
  The assembled-report scan is only allowed to recompute S5 from its checks
  when S5 completed with existing checks; a crashed S5 stays `FAIL`.

The JSON report includes per-check evidence and `source` tags, sanitized
transcripts, scenario evidence boundaries, separated source summaries, scope
and scope outcome, isolation metadata, sanitization mode, and SHA-256 hashes of
the exact inputs validated:

- `scripts/opencode_fleet.py`: `1f5beda828f87b0474f1b5c14f6e3352188971203cbaec4b3156a44c75031fb9`
- `SKILL.md`: `2a47bd1b4a359e7158e184e198936296f83d6744d1bb5e64719f9702eab15992`
- `references/recovery.md`: `7156ad5937f0ca0b9b3ce456c887b74c5d9a772c9e7a43c71714daf46718c29f`

## Sanitized transcript excerpts

```text
S1: brief #101 -> exit 0, branch=issue/101-resume-check
    resume: status live=1 state=working head=<sha> changed=True
    duplicate issue exit=9; duplicate branch exit=9; workers=1
    verify-isolation: isolated=True; base_leaks=0; changed=True

S2: update finished without gate -> exit 10
    gate H1=<sha> -> PASS; update finished -> exit 0 state=review_ready
    new commit H2=<sha> invalidates H1 gate -> exit 10 (stale=INCONCLUSIVE)
    re-gate H2 -> exit 0; update -> exit 0
    followup clears gate (None); update finished -> exit 10
    failing gate -> exit 10 (gate.ok=false); update -> exit 10
    harness-local classifier simulation: matching success=PASS;
      wrong/stale sha=INCONCLUSIVE; skipped=INCONCLUSIVE; failure=FAIL;
      timed out=INCONCLUSIVE; missing evidence=INCONCLUSIVE;
      missing prerequisite=BLOCKED

S3: transient gate attempt 1 (harness-driven) -> exit 10, attempts=1
    bounded retry attempt 2 (harness-driven; CLI has no retry loop) -> exit 0, attempts=2
    reuse: session=ses_301 PR unchanged; duplicate brief exit=9; workers=1
    persistent gate: harness stopped after attempts=2; finish refused exit=10;
      escalation is simulated policy=True
    simulated policy (not fleet CLI): transient=retry once, then record success;
      persistent=update existing issue #900; second-new=update existing issue #901;
      created_issues=1
    sanitized failure evidence (pattern fixtures): gate failed: token=[REDACTED];
      github=[REDACTED_GH_TOKEN]; provider=[REDACTED_PROVIDER_KEY];
      Authorization: [REDACTED]; api_key=[REDACTED]; password="[REDACTED]";
      secret='[REDACTED]'; {"api_key": "[REDACTED]"}; Authorization: [REDACTED];
      password=[REDACTED]

S4 (simulation): ok -> PASS (health 1, version 1)
    flaky -> PASS (health 2, version 1)
    persistent -> FAIL (health 2, version NOT_RUN, escalate=True)
    missing_version/mismatch -> INCONCLUSIVE (health 1, version 1)
    malformed/non-JSON/scalar health -> INCONCLUSIVE (health 1, version NOT_RUN)
    degraded health (status=down) -> FAIL (health 1, version NOT_RUN)
    forbidden health (403) -> INCONCLUSIVE (health 1, version NOT_RUN)
    malformed/non-JSON/scalar version -> INCONCLUSIVE (version 1)
    methods=['GET']; hosts=['127.0.0.1']

S5: commands=[brief, record, launch-failed, update, status, diff,
      verify-isolation, gate, qa, followup, close, readiness]
    structural doc checks: merge/rollback/outcome/retry boundaries found
    sandbox: remotes=none, main_unchanged=True, base_clean=True
    all GIT_* env stripped; global/system git config=/dev/null; signing disabled
    leaked_fixture_count=0; production_host_hits=0
      scope=assembled report including S1-S5 checks/transcripts and metadata
    harness HTTP probe hosts=['127.0.0.1'] (scope: harness HTTP client only)

summary: real_cli_checks=PASS; harness_simulation_checks=PASS; static_checks=PASS
fleet_cli_scenarios=PASS (S1, S2, S3, S5)
scope=all outcome: PASS
scope=real-cli outcome: PASS
```

## Discovered gaps and limitations

- **Tracked separately: no deployed commit/version endpoint.** The production
  API exposes `/health`, `/readiness`, and `/liveness`, but no endpoint reports
  the deployed Git commit (`src/api/health.py` returns a hard-coded `"1.0.0"`).
  A real post-deploy version check must therefore be reported as
  `INCONCLUSIVE` until
  [#163](https://github.com/tcyber925-del/Ethiosci-AI-Assistant/issues/163)
  adds one. No production code was changed in this validation-only issue.
- `status` reports ledger state; confirming reality requires the protocol's
  reconciliation steps (`verify-isolation`, worktree/branch/PR/CI inspection),
  as demonstrated in S1.
- S2's classifier and S3's retry/escalation/issue-reuse policy and S4's deploy
  probe policy are harness simulations of the documented protocol; `gate`
  remains the only programmatic enforcement point in `opencode_fleet.py`.
  Their checks are tagged `harness_simulation` and summarized separately from
  `fleet_cli` checks. The default `--scope all` exit requires all sources to
  pass; `--scope real-cli` (used by the deploy-gating CI job) requires real CLI
  checks and every fleet-CLI-executing scenario, so simulations/static checks
  inside mixed scenarios S2/S3/S5 still contribute through their scenario
  outcome, while the S4 simulation does not execute the fleet CLI and does not
  gate that scope.
- The harness does not sandbox OS-level subprocess network egress; it documents
  the narrower subprocess-env and loopback-client boundary it actually enforces.

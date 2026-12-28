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

| Scenario | Kind | Executes fleet CLI? | What is simulated in the harness |
|---|---|---|---|
| `S1_resume_reconcile_cli` | `real_cli` | Yes | Nothing; end-to-end continuation/duplication checks through the CLI. |
| `S2_commit_bound_verification_mixed` | `mixed` | Yes | The CI/check outcome classifier table (documented labels implemented in the harness); gate/update binding is real CLI behavior. |
| `S3_failure_recovery_mixed` | `mixed` | Yes | Harness calls `gate` twice for the one-retry rule; retry/escalation/issue-reuse policy planning and the sanitizer self-test are harness code. |
| `S4_deploy_probe_policy_simulation` | `simulation` | No | The entire post-deploy health/version probe policy and mock responses. No fleet CLI deploy/probe command exists and no production endpoint is called. |
| `S5_safety_boundaries` | `mixed` | Yes | Documentation structural checks and report scans are harness checks; CLI help and sandbox Git invariants are real. |

## Result summary

| Scenario | Outcome | Key evidence |
|---|---|---|
| S1 — resume/reconcile | **PASS** | Fresh `status` restored the live worker (`working`, expected branch/session); `verify-isolation` returned `isolated: true`, `changed: true`, zero base leaks; duplicate issue and duplicate branch briefs both exited `9`; ledger and worktree count stayed at 1. |
| S2 — commit-bound verification | **PASS** | `update --status finished` exited `10` with no gate; gate at `H1` passed and allowed `review_ready`; after a new commit at `H2`, the `H1` gate was rejected (`exit 10`, head mismatch); re-gate at `H2` passed; `followup` cleared the gate and blocked `finished`; failing gate recorded `ok: false` and blocked `finished`. The harness-local classifier labeled stale/wrong-SHA/skipped/timed-out/missing evidence `INCONCLUSIVE`, missing prerequisite `BLOCKED`, failure `FAIL`, and only matching success `PASS`. |
| S3 — failure recovery | **PASS** | Transient gate failure: harness-driven attempt 1 `FAIL` (`exit 10`), attempt 2 `PASS` (`exit 0`, exactly 2 attempts); persistent failure stopped after 2 harness-driven attempts, stayed unready, and the simulated policy escalated; same worker/session/PR reused with no duplicate worker; simulated issue policy reused issue `#900` and avoided duplicate issues; best-effort sanitizer redacted all five synthetic credential fixtures before reporting. |
| S4 — deploy probe policy (simulation) | **PASS** | Loopback mock only, GET-only: `ok` → PASS (1 health attempt); `flaky` → PASS after 2 health attempts (one retry); `persistent` → FAIL after 2 attempts, escalated, version not queried; `missing_version`/`mismatch` → INCONCLUSIVE; malformed JSON, non-JSON, JSON scalar, and deterministic 4xx health responses → INCONCLUSIVE with **no retry**; malformed/non-JSON/scalar version responses → INCONCLUSIVE. |
| S5 — safety boundaries | **PASS** | Fleet CLI command list contains no `merge`/`deploy`/`rollback`/`push`/`release`/`apply`; structural markdown checks find human-only merge and no-automatic-rollback boundaries, all four outcome labels, and the one-retry bound without exact-prose matching; sandbox repo had no remotes, `main` unchanged, base checkout clean; report contained zero credential fixtures and zero production hostnames; harness HTTP probes contacted only `127.0.0.1`. |

No production deployment or production-changing action was triggered. All
mutations happened in a temporary sandbox git repository with an isolated
ledger, worktree root, and review root.

## Isolation and sanitization guarantees (measured, not broad claims)

- **Subprocess environment:** `clean_env()` removes inherited Git control/object
  variables (including `GIT_OBJECT_DIRECTORY` and
  `GIT_ALTERNATE_OBJECT_DIRECTORIES`), proxy variables (`HTTP_PROXY`,
  `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, and lower-case variants), and
  `FLEET_GATE_COMMANDS` before invoking git, the fleet CLI, or the S5 `--help`
  subprocess. It also sets `GIT_CONFIG_GLOBAL=/dev/null`,
  `GIT_CONFIG_SYSTEM=/dev/null`, and `GIT_TERMINAL_PROMPT=0`. Each sandbox repo
  explicitly disables commit/tag signing and points `core.hooksPath` at an empty
  sandbox directory, so host Git config cannot alter sandbox runs.
- **Network boundary:** There is **no OS-level egress sandbox**. The harness's
  HTTP client rejects non-loopback URLs before making a request, ignores proxy
  environment variables (`ProxyHandler({})`), refuses redirects, and records
  hosts it contacts in `OBSERVED_HOSTS`. That log covers only the harness HTTP
  client's requests; it is not proof about arbitrary subprocess network
  behavior. Fleet subprocesses have no remotes and receive no proxy variables.
- **Sanitization:** Redaction is **best-effort pattern-based** for the tested
  credential shapes (classic and fine-grained GitHub token prefixes, provider
  style keys such as `sk-`/`AIza`/`AKIA`/`xox*`, bearer values, and
  token/api-key/password/secret/authorization assignments), plus sandbox path
  replacement. It is not a general secret detector. Tests use obvious synthetic
  fixtures and verify none appear in the report.

## Reproduce

```bash
python3 .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  --output /tmp/opencode/fleet-recovery-report.json

python3 -m pytest .opencode/skills/parallel-issue-fleet/tests/ -q
```

CI runs the skill test suite in the focused `skill-tests` job in
`.github/workflows/ci.yml` (`python -m pytest
.opencode/skills/parallel-issue-fleet/tests/ -q`). `skill-tests` is also listed
in the `deploy` job's `needs`, so a failing skill suite blocks deployment on
`main` pushes rather than only marking the workflow failed.

The JSON report includes per-check evidence and `source` tags, sanitized
transcripts, scenario evidence boundaries, separated source summaries, isolation
metadata, sanitization mode, and SHA-256 hashes of the exact inputs validated:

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
    reuse: same session/PR; duplicate brief exit=9; workers=1
    persistent gate: harness stopped after attempts=2; finish refused exit=10
    simulated policy (not fleet CLI): persistent=update existing issue #900;
      second-new=update existing issue #901; created_issues=1
    sanitized evidence: gate failed: token=[REDACTED]
      github=[REDACTED_GH_TOKEN] provider=[REDACTED_PROVIDER_KEY]
      Authorization: [REDACTED] [REDACTED] api_key=[REDACTED]

S4 (simulation): ok -> PASS (health 1, version 1)
    flaky -> PASS (health 2, version 1)
    persistent -> FAIL (health 2, version NOT_RUN, escalate=True)
    missing_version/mismatch -> INCONCLUSIVE (health 1, version 1)
    malformed/non-JSON/scalar/4xx health -> INCONCLUSIVE (health 1, no retry)
    malformed/non-JSON/scalar version -> INCONCLUSIVE (version 1)
    methods=['GET']; hosts=['127.0.0.1']

S5: commands=[brief, record, launch-failed, update, status, diff,
      verify-isolation, gate, qa, followup, close, readiness]
    structural doc checks: merge/rollback/outcome/retry boundaries found
    sandbox: remotes=none, main_unchanged=True, base_clean=True
    env stripped; global/system git config=/dev/null; signing disabled
    leaked_fixture_count=0; production_host_hits=0
    harness HTTP probe hosts=['127.0.0.1'] (scope: harness HTTP client only)

summary: real_cli_checks=PASS; harness_simulation_checks=PASS; static_checks=PASS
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
  `fleet_cli` checks, but the top-level exit status still requires all sources
  to pass.
- The harness does not sandbox OS-level subprocess network egress; it documents
  the narrower subprocess-env and loopback-client boundary it actually enforces.

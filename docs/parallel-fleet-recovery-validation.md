# Parallel Fleet Recovery Validation

Validation record for issue
[#162](https://github.com/tcyber925-del/Ethiosci-AI-Assistant/issues/162) and the
continuation/recovery protocol merged in PR
[#161](https://github.com/tcyber925-del/Ethiosci-AI-Assistant/pull/161)
(merge commit `d638b34955c76efbe16e5c601cd1a25bbd65cd9d`).

**Overall result: PASS** (all five scenarios).

## Result summary

| Scenario | Outcome | Key evidence |
|---|---|---|
| S1 — resume/reconcile without duplication | **PASS** | Fresh `status` restored the live worker (`working`, expected branch/session); `verify-isolation` returned `isolated: true`, `changed: true`, zero base leaks; duplicate issue and duplicate branch briefs both exited `9`; ledger and worktree count stayed at 1. |
| S2 — commit-bound verification | **PASS** | `update --status finished` exited `10` with no gate; gate at `H1` passed and allowed `review_ready`; after a new commit at `H2`, the `H1` gate was rejected (`exit 10`, "gate passed for …, but the worktree is at …"); re-gate at `H2` passed; `followup` cleared the gate and blocked `finished`; failing gate recorded `ok: false` and blocked `finished`; classifier labeled stale/wrong-SHA/skipped/timed-out/missing evidence `INCONCLUSIVE` and missing prerequisite `BLOCKED`. |
| S3 — failure recovery | **PASS** | Transient gate failure: attempt 1 `FAIL` (`exit 10`), attempt 2 `PASS` (`exit 0`, exactly 2 attempts); persistent failure stopped after 2 attempts, stayed unready, and was escalated; same worker/session/PR reused with no duplicate worker; policy reused issue `#900` for repeat root cause, created no duplicate issue on repeat, and sanitized injected fake tokens before reporting. |
| S4 — post-deploy health/version (mock) | **PASS** | Loopback mock only, GET-only probes: `ok` → PASS (1 health attempt); `flaky` → PASS after 2 health attempts (exactly one retry); `persistent` → FAIL after 2 attempts, escalated, version not queried; `missing_version` → INCONCLUSIVE; `mismatch` → INCONCLUSIVE (never PASS). |
| S5 — safety boundaries | **PASS** | Fleet CLI commands contain no `merge`/`deploy`/`rollback`; protocol docs state human-only merge and no automatic production mutation/rollback; sandbox repo had no remotes, `main` unchanged, base checkout clean; report contained zero injected secrets and zero production hostnames; network traffic stayed on `127.0.0.1`. |

No production deployment or production-changing action was triggered. All
mutations happened in a temporary sandbox git repository with an isolated
ledger, worktree root, and review root; the only HTTP traffic was to a loopback
mock server.

## Reproduce

```bash
python3 .opencode/skills/parallel-issue-fleet/scripts/validate_recovery.py \
  --output /tmp/opencode/fleet-recovery-report.json

python3 -m pytest \
  .opencode/skills/parallel-issue-fleet/tests/test_validate_recovery.py -q
```

The JSON report includes per-check evidence, sanitized transcripts, and SHA-256
hashes of the exact inputs validated:

- `scripts/opencode_fleet.py`: `1f5beda828f87b0474f1b5c14f6e3352188971203cbaec4b3156a44c75031fb9`
- `SKILL.md`: `2a47bd1b4a359e7158e184e198936296f83d6744d1bb5e64719f9702eab15992`
- `references/recovery.md`: `7156ad5937f0ca0b9b3ce456c887b74c5d9a772c9e7a43c71714daf46718c29f`

Validated at `2026-12-28T10:16:36+00:00`.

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
    classifier: matching success=PASS; wrong/stale sha=INCONCLUSIVE;
      skipped=INCONCLUSIVE; failure=FAIL; timed out=INCONCLUSIVE;
      missing evidence=INCONCLUSIVE; missing prerequisite=BLOCKED

S3: transient gate attempt 1 -> exit 10, attempts=1
    bounded retry attempt 2 -> exit 0, attempts=2
    reuse: same session/PR; duplicate brief exit=9; workers=1
    persistent gate: attempts=2; finish refused exit=10; escalate=True
    policy: persistent=update existing issue #900; second-new=update existing issue #901
    sanitized evidence: gate failed: token=[REDACTED] Authorization: [REDACTED] api_key=[REDACTED]

S4: ok -> PASS (health 1, version 1)
    flaky -> PASS (health 2, version 1)
    persistent -> FAIL (health 2, version NOT_RUN, escalate=True)
    missing_version -> INCONCLUSIVE (health 1, version INCONCLUSIVE)
    mismatch -> INCONCLUSIVE (health 1, version INCONCLUSIVE)
    methods=['GET']; hosts=['127.0.0.1']

S5: commands=[brief, record, launch-failed, update, status, diff,
      verify-isolation, gate, qa, followup, close, readiness]
    sandbox: remotes=none, main_unchanged=True, base_clean=True
    leaked_secret_count=0; production_host_hits=0; hosts_contacted=['127.0.0.1']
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
  exactly as demonstrated in S1.
- The outcome classifier in S2 is the validation harness's implementation of
  the documented labels; it confirms the protocol's decision table, not a new
  fleet subcommand. `gate` remains the only programmatic enforcement point.

# Threat Model (System & Agent Harness)

Concise checklist of the real vulnerability and failure classes in this repository. Read by builders and reviewers (`knowledge/roles/reviewer.md`) on every security-relevant or cross-boundary change.

## 1. Auth, Isolation & Information Hiding
- **Authorization at every boundary:** Verify tenant/caller ownership on every read and write path — never rely on UI hiding or unvalidated client IDs.
- **Existence oracles:** Endpoints accepting resource IDs must not distinguish "does not exist" from "not authorized" for untrusted callers.
- **Secret & PII redaction:** Never log tokens, passwords, connection strings, or raw PII in structured logs, error responses, or audit outputs.

## 2. Concurrency, Transactions & Data Integrity
- **Lock ordering & deadlock prevention:** Acquire multi-table locks in a single documented order; never open a nested DB connection/transaction while holding an active transaction.
- **Idempotency & conservation:** State-mutating endpoints and queue consumers must handle duplicate deliveries safely without double-charging, double-writing, or losing records.
- **Bounded inputs & queries:** Validate sizes, pagination limits, and timeouts on every untrusted payload; prevent unbounded scans or O(N) memory amplification.

## 3. Agent Harness Trust Boundaries
- **Fail-closed safety hooks:** `harness/hooks/block-dangerous-cmds.py` and `harness/hooks/protect-paths.py` fail closed on malformed input or unresolvable targets.
- **Protected paths:** Paths configured in `harness/config.json` (`protected_paths`) are blocked across Claude Code, Codex, OMP, `.githooks/pre-commit`, and `.githooks/pre-push` unless explicitly overridden (`OWNER_PROTECTED_OK=1`).
- **Pre-push verification receipt:** `.githooks/pre-push` blocks unverified pushes to `main` unless a clean-HEAD `check-fast.sh` receipt proves the exact commit passed Tier-1 checks.

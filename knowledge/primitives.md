# Shared Modules & Code Map

**Audience:** Planners, implementers, fixers, reviewers, and auditors — read before designing, writing, or reviewing code so you extend canonical modules instead of duplicating them.
**Anti-bloat rule:** List **module paths and ownership only**. Never append struct fields, version constants, or per-PR changelogs here — inspect the linked file for details.

## Core Domain *(replace with your real paths)*
- **Domain model & rules:** `src/core/` — pure business logic, validated domain types, state transitions (zero I/O).
- **Config & schemas:** `src/config/` — validated config loading and schema definitions.

## Boundaries, Storage & Integrations *(replace with your real paths)*
- **Persistence & migrations:** `src/storage/`, `migrations/` — canonical repository layer, connection pool factory, and transaction helpers.
- **External APIs / CLI:** `src/api/` — request parsing, auth middleware, shared error redaction, and serialization.
- **Shared utilities:** `src/shared/` — canonical time/clock injection, retry/backoff helpers, ID generators, structured logging.

## Tooling, Harness & Verification
- **Fast gate & diff audit:** `scripts/check-fast.sh`, `scripts/diff-audit.py`, `scripts/eval-routing.py`.
- **Worktrees & landing:** `scripts/slot.sh`, `scripts/land-slice.sh`.
- **Central Question Box & decisions:** `scripts/qbox.py`, `docs/decisions-settled.json`.

## Leave Alone Unless Explicitly Scoped / Audited
Do not extend, duplicate, or opportunistically delete these during unrelated feature work (log issues for a dedicated audit pass instead):
- **Owner-protected paths:** Listed in `harness/config.json` (`protected_paths`), mechanically enforced by `harness/hooks/protect-paths.py` and `.githooks/`.
- **Legacy / deprecated surfaces:** *(List any legacy modules still live in production that should not get new callers.)*

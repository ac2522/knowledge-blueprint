# System Architecture

Holistic map of `<Project Name>` across active modules/services, data ownership boundaries, performance & security layers, and planned future extensions. Open [shared modules](../knowledge/primitives.md) for canonical file paths.

## 1. Subsystem & Service Boundaries *(replace with your real components)*
- **Core domain (`src/core/`):** Pure business rules, state transitions, and domain types. Strictly zero I/O or transport coupling so logic is fast and deterministic to test.
- **Storage & persistence (`src/storage/`, `migrations/`):** Authoritative database layer, transaction/lock ordering, additive migrations, and retention policies.
- **External boundaries (`src/api/`, `src/cli/`):** Auth/authn middleware, request validation, rate limiting, serialization, and error redaction.
- **Background jobs / pipelines (`src/workers/`):** Idempotent async consumers, dead-letter handling, and backpressure controls.
- **Verification & harness (`scripts/`, `harness/`):** Fast Tier-1 gate, diff anti-gaming audit, harness evals, and central Question Box.

## 2. Data Ownership & Consistency Shape
- State clearly which store/service is authoritative for each domain entity.
- Document idempotency keys, retry semantics, and migration compatibility windows (e.g., expand-contract zero-downtime migrations).

## 3. Performance, Resilience & Security Shape
- **Measured hot paths:** Name critical workloads, target latency/throughput budgets, and the fixed benchmark commands that guard them.
- **Mechanical guardrails:** Static linters, protected-path hooks (`harness/config.json`), pre-push receipts, and threat-model checks (`docs/threat-model.md`).

## 4. Planned Extensions *(design ahead cleanly — do not pre-build speculatively)*
List known upcoming roadmap capabilities so today's interfaces and schemas leave clean extension seams instead of forcing rewrites:
- *(Example: multi-tenant isolation, webhook delivery v2, audit-log export, pluggable storage backend.)*

## Deeper References
- Canonical file ownership & reuse map: [shared modules](../knowledge/primitives.md)
- Ranked vision & locked constraints: [core beliefs](core-beliefs.md)
- Security & trust boundaries: [threat model](threat-model.md)
- Curated settled decisions: [design decisions](design-decisions.md)

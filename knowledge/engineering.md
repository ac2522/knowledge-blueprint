# Engineering Philosophy & Craft

Timeless engineering principles for this codebase. Read [architecture](../docs/architecture.md) for the high-level subsystem map and [shared modules](primitives.md) for exact canonical files to reuse.

## Core Craft Principles
- **Lazy senior craft (minimal, self-documenting, contract-first):** Write the smallest clean code that solves the root problem. Prefer explicit contracts/interfaces and composable modules built for future extension without speculative bloat. Let clear names, types, and control flow document the code (comments explain only surprising invariants/tradeoffs; history belongs in Git).
- **Design ahead for planned extensions:** Before speccing or building a slice, check adjacent plans ([architecture](../docs/architecture.md), `docs/plans/`) so today's contracts and schemas make upcoming work easy to plug in without preventable rework — without pre-building speculative features.
- **Enforce invariants in types & narrow boundaries:** Prefer domain types over raw primitives, keep visibility narrow by default, and propagate explicit errors instead of panicking/crashing on bad input — so invalid states fail early or degrade cleanly.
- **Pure core, thin shell & cohesive boundaries:** Keep business/domain logic pure and I/O-free behind thin transport/storage/CLI shells, and split modules naturally along cohesive responsibilities when a unit stops being easy to reason about or test in isolation.
- **Reuse first — refactor instead of duplicating:** Read [shared modules](primitives.md) before designing or editing so new work extends canonical modules. When an existing piece isn't abstracted for reuse yet and you would otherwise copy it, refactor the shared piece into a reusable abstraction and build on it. Leave unrelated legacy code alone mid-feature — log it for a dedicated audit pass.
- **Diagnose the why — never overfit or band-aid:** Owner wording often describes a *symptom* or feeling rather than the literal fix — identify the underlying cause, state diagnosis + small fix in 2–3 lines, and proceed (ask only when genuinely unsure).
- **Data-driven & composable over hardcoded sprawl:** Model extensible entities, rules, workflows, and configurations via validated data/schemas and composable components rather than growing switch/enum monoliths.
- **Postel's Law & graceful fault tolerance:** Strict, validated contracts out; resilient, zero-deadlock handling in. Handle retries, partial failures, idempotency, and concurrent writers cleanly without corrupting state.
- **Upstream fixes & cross-feature wiring:** Extrapolate failures to their root class and prefer deterministic code/linter/hook guards over prose rules. When changing shared schemas, APIs, or configs, wire and verify adjacent consumers in the same slice.

## System Invariants *(customize for your stack)*
- **Authoritative state & backwards-compatible evolution:** Define clear ownership for persistent data, make migrations additive/safe, and preserve idempotency across retries and restarts.
- **Measured performance:** Benchmark hot paths, queries, and batch pipelines locally on a fixed workload before and after changes; avoid N+1 queries, unbounded scans, and unnecessary per-item allocations.
- **Structured observability:** Use consistent structured logging/metrics with typed fields and zero secrets or PII. Keep pure domain modules free of logging/I/O side effects.
- **Focused behavioral tests:** Test behavior and real failure modes without pinning incidental internals or prose. Never weaken or delete tests to make a change pass.

## Further Detail
- Holistic subsystem overview: [architecture](../docs/architecture.md)
- Canonical modules to reuse: [shared modules](primitives.md)
- Security & trust boundaries: [threat model](../docs/threat-model.md)
- Verification & tool index: [fast pipeline](fast-pipeline.md) · [tools](tools.md)

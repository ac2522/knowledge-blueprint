# Core Beliefs
> v1.0 · amend explicitly with date & rationale, never silently

## Vision
<2–4 sentences describing what this system is, who uses it, and what success looks like.>

## Priorities (Ranked)
> When goals collide, the higher rank wins.

1. **Data & value integrity** — authoritative state never corrupts, duplicates, or silently drops records. Correctness beats throughput.
2. **Operational reliability** — transient upstream faults recover cleanly; jobs and APIs never deadlock or wedge.
3. **Predictable performance & cost** — hot paths are measured; idle or unused tenants/workloads stay near-zero cost.
4. **One cohesive architecture** — extend shared primitives rather than creating parallel one-off systems.
5. **Developer & operator clarity** — explicit contracts, actionable error messages, zero hidden magic.

## Locked Decisions *(replace with your real non-negotiable choices)*
- **Example — Additive-only schema migrations:** Never drop or rename live columns in a single deploy; always expand, backfill, switch reads, then contract.
- **Example — Single source of truth for authz:** Authorization checks live in one shared policy layer, never scattered ad-hoc across handlers.

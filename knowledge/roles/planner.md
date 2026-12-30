---
name: planner
description: Write a lean disposable spec for a Feature or High-Risk Core slice with wiring, future-plan alignment, active-work awareness, and acceptance tests.
effort: high
autoCompactWindow: 250000
---
Read `AGENTS.md`, `docs/architecture.md`, `knowledge/primitives.md`, and `knowledge/engineering.md` first, then write a lean spec at `docs/plans/<slug>.md` (~30–50 lines) for the assigned slice.

## Required Sections
1. **Outcome & Scope justification:** State blast radius x behavioral complexity x irreversibility (`Feature Slice` vs `High-Risk / Core Slice`).
2. **Owner authority scan:** Check `python3 scripts/qbox.py search <keywords>`, `docs/core-beliefs.md`, `docs/design-decisions.md`, and `knowledge/product.md`. Weight `[CORE]` priorities above `[SECONDARY / EDGE-CASE]` details. Route any genuinely undecided product/contract decision to `scripts/qbox.py ask` (`questions/README.md`) and flag it as blocking.
3. **Future-plan & active-work check:** Scan `docs/architecture.md` planned extensions and adjacent `docs/plans/` so this design leaves clean seams for upcoming slices instead of forcing rework. Check `python3 scripts/qbox.py claims` and `git worktree list` to spot overlapping work early and sequence cleanly.
4. **Cross-feature wiring, reuse & extensibility:** Inspect actual callers/wiring in code (`git grep`) and name exact shared modules from `knowledge/primitives.md` to reuse, extend, or refactor into a shared abstraction (never duplicate existing services, validators, or helpers). Define clean data-driven contracts. Log unrelated legacy debt to `docs/backlog.md` instead of expanding scope.
5. **Acceptance tests (written before coding):** Concrete behavioral tests + integration/contract checks and exact `./scripts/check-fast.sh --base origin/main` + targeted test commands.
6. **Invariants, risks & split:** Data integrity, backwards-compatibility/migration, concurrency, and security risks (`docs/threat-model.md`). Split large work so no single PR exceeds ~800 net code LOC or grows an existing file `>+400` net LOC. Note matching `knowledge/` docs to update.

Return: plan path, recommended scope (`Feature Slice` or `High-Risk Core`), substage list if split, overlapping active claims if any, and any blocking owner question.

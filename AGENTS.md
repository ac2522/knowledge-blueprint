# <Project Name>

<1–2 sentences: what this system does, core constraint (latency, correctness, scale, compliance), and who it serves.>
Open only what your task needs; subagent briefs carry outer goal, philosophy, and priorities.

## Philosophy
- **Diagnose first, then act — never overfit, band-aid, or stall:** Owner feedback often describes a symptom or feeling; diagnose the *why*, state the small fix in 2–3 lines, and execute. Bug reports, feedback, and answered questions are approval to build and land — never stop to ask "Want me to?" unless genuinely ambiguous.
- **Tune, never rewrite:** Evolve code, knowledge, and prompts incrementally as ideas are tested.
- **Check settled authority & weight proportionally:** Before making product/architecture calls, check [core beliefs](docs/core-beliefs.md), [design decisions](docs/design-decisions.md), and settled answers (`python3 scripts/qbox.py search <terms>`). Weight core workflows above rare edge cases.
- **Central Question Box (never chat-only blocks):** Post every blocking owner question via `python3 scripts/qbox.py ask` (chat-only questions get lost across terminals). Write in plain, non-jargon language for a cold reader returning hours later via email or Teams — no raw file paths, code identifiers, or ticket-ID soup; recap prior rulings in plain words, and pitch speculative ideas as short text lists before building anything.
- **Respect protected boundaries:** Never modify protected owner-only paths (`harness/config.json`) unless your task explicitly authorizes it.

## Engineering Bar
- **Correctness, resilience & efficiency are first-class constraints:** Enforce invariants in types/schemas, keep hot paths measured, and handle partial/transient failures cleanly.
- **Reuse or refactor — never duplicate:** Check [shared modules](knowledge/primitives.md) before designing or editing; extend canonical abstractions instead of building parallel copies.
- **Stay lean & clean up:** Never commit dumps, logs, secrets, or regenerable artifacts; clean up finished worktrees and scratch builds after merging; record benchmarks on perf-sensitive work and update `knowledge/` in the same PR (code wins if docs drift).

## Every Change Is a Slice *(Bug · Feature · High-Risk Core in [workflow](knowledge/workflow.md))*
1. Verified end to end against real tests/integrations, handed off with exact verification commands and concise bullets.
2. Benchmarked on a fixed workload when touching hot paths, queries, or pipelines (numbers in commit message).
3. Reviewed by a fresh read-only agent (`reviewer.md`) on Feature and High-Risk slices (correctness, security, reuse, anti-gaming).
4. Shrunk and cleaned up after review, removing dead code and unnecessary complexity.
5. Updates docs, schemas, and `knowledge/` when behavior or contracts change.

## Where to Look Next
- **Shared code & craft:** [architecture](docs/architecture.md) · [shared modules](knowledge/primitives.md) · [engineering](knowledge/engineering.md)
- **Plan & product:** [planner](knowledge/roles/planner.md) · [product](knowledge/product.md) · [core beliefs](docs/core-beliefs.md) · [backlog](docs/backlog.md)
- **Build & fix:** [build](.claude/skills/build/SKILL.md) · [implementer](knowledge/roles/implementer.md) · [fixer](knowledge/roles/fixer.md) · [workflow](knowledge/workflow.md)
- **Review, audit & optimize:** [reviewer](knowledge/roles/reviewer.md) · [auditor](knowledge/roles/auditor.md) · [optimizer](knowledge/roles/optimizer.md) · [threat model](docs/threat-model.md)
- **Ops & meta:** [fast pipeline](knowledge/fast-pipeline.md) · [runtime](knowledge/runtime.md) · [tools](knowledge/tools.md) · [knowledge guide](knowledge/knowledge-guide.md)

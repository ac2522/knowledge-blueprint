---
name: build
description: "Use when implementing, fixing, or shipping a feature slice, bug fix, or unblocked owner-answer task end-to-end on the lean worktree workflow (main agent only). Triggers: '/build', 'build slice', 'implement Q0xxx', 'ship feature', 'work on unblocked answer'."
allowed-tools: Read, Write, Edit, Glob, Grep, Bash, Agent
metadata:
  maturity: active
---

# /build

Main-agent end-to-end slice workflow: warm worktree slot, Question Box claims & answers, fast Tier-1 verification, independent read-only review, deterministic fast-forward land, and slot release.

## Inputs
- `target` (optional): feature slug, QID (`Q0012`), issue ID, or bug. Omitted -> run `python3 scripts/qbox.py ready`, `python3 scripts/qbox.py unapplied`, and `python3 scripts/qbox.py claims` (plus `scripts/slot.sh status`); pick one unblocked, unclaimed high-value slice (prioritize ready-to-resume tasks, unapplied owner answers, and P0/P1 items in `docs/backlog.md`).

## Procedure
1. **Claim & isolate immediately:** Before deep code reading, claim your slice (`python3 scripts/qbox.py claim <slug> --area <area> --branch <kind>/<slug>`) and acquire a warm slot (`WT=$(scripts/slot.sh acquire <kind>/<slug> --area "<area>")`) — or if all slots are busy, `git fetch origin main && git worktree add -b <kind>/<slug> .worktrees/<slug> origin/main`. Always target `$WT` explicitly (`git -C "$WT" ...` or `(cd "$WT" && ...)`) and prefer native file tools with absolute paths inside `$WT` so file hooks fire immediately. Leave the root checkout untouched.
2. **Load authority:** Read `AGENTS.md`, `docs/architecture.md` (when crossing subsystems), `knowledge/primitives.md`, `python3 scripts/qbox.py unapplied` / `python3 scripts/qbox.py search <keywords>` (never read all of `docs/decisions-settled.json` raw into context), and `docs/threat-model.md` (for storage/API/security changes). Honor all settled decisions and `[CORE]` vs. `[SECONDARY / EDGE-CASE]` weighting.
3. **Implement, benchmark & verify:** Reuse or refactor before adding; delete replaced code. Answer = approval to execute and land immediately (never pause to ask "Want me to proceed?" unless genuinely ambiguous):
   - Write a failing test first on bugs and high-risk paths.
   - Prove end-to-end behavior with `(cd "$WT" && ./scripts/check-fast.sh --base origin/main)` plus targeted integration/contract tests.
   - Benchmark hot-path, query, or pipeline changes on a fixed workload and record before/after numbers in the commit message.
   - Update docs, schemas, and matching `knowledge/` files when behavior or tooling changes.
4. **Escalate genuine blocks (never chat-only):** When an unsettled product/contract decision genuinely blocks progress, post concise plain-language optioned question(s) via `python3 scripts/qbox.py ask --title "..." --context "..." --option "..." --option "..."` (revise an open question in place with `--id <QID> --replaces "<old title>"`; withdraw with `qbox.py withdraw <QID> --reason "..."`). Park cleanly via `python3 scripts/qbox.py block --task <slug> --qid <QID>... --summary "..." --worktree "$WT" --claim <slug> --park` (commits safe WIP, pushes branch, releases slot/claim, records 1-click resume command), then exit cleanly or move on to unblocked work.
5. **Independent review & shrink pass:** For Feature / High-Risk slices, spawn fresh read-only reviewer subagent(s) passing **explicitly in the prompt**: `knowledge/roles/reviewer.md`, `knowledge/primitives.md`, `docs/threat-model.md`, the 3-dot diff `git -C "$WT" diff "$(git -C "$WT" merge-base origin/main HEAD)" HEAD`, `python3 scripts/diff-audit.py --base origin/main` output, and raw verify/benchmark logs (never rely on subagents auto-loading role files or following links). Fix all `P0`/`P1` findings, do a shrink/cleanup pass removing dead code, and re-verify (max 2 rounds; log residual minor `P2` notes).
6. **Land & release slot:** Commit cleanly inside `$WT`, then run:
   `scripts/land-slice.sh --worktree "$WT" --slug <slug> --summary "<summary>" [--qid <QID>...] --claim <slug> --release-slot`
   Rebases onto `origin/main`, runs `check-fast.sh --base origin/main` once (emitting pre-push SHA receipt), FF-pushes under lock, marks applied QIDs, releases claim and warm slot.
7. **Report:** Commit SHA, concise bullets of what changed, exact verification commands/results, benchmark numbers (if applicable), QIDs applied, and any friction hit.

## Failures -> Recovery
- Claim conflict -> pick a disjoint slice; never duplicate active work.
- Blocked on owner product/business call -> post via `qbox.py ask` + `qbox.py block --park` (step 4) and move on.
- Rebase conflict -> resolve inside `$WT`, re-run `check-fast.sh`, re-review non-trivial conflict hunks, re-run `scripts/land-slice.sh`.
- Failed review -> validate findings (`fixer.md`), fix root cause, re-verify, re-review before landing.

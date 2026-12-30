# Workflow

Canonical process for shipping work safely in parallel via `/build` ([SKILL.md](../.claude/skills/build/SKILL.md)).

## Scope Tiers & Role Separation
- **Bug / Small Fix (low risk — docs, isolated single-file fixes, reversible script edits):** Builder (fail-first test on bugs) + `./scripts/check-fast.sh --base origin/main`. No heavyweight spec or multi-round ceremony.
- **Feature Slice (standard product logic, APIs, pipelines, cross-module changes):** Lean spec (when non-trivial) + Builder + `check-fast.sh` + targeted integration tests + fresh read-only Reviewer (`knowledge/roles/reviewer.md`).
- **High-Risk / Core Slice (storage/migrations, auth/security, financial/billing invariants, shared contracts):** Failing test first + `check-fast.sh` + targeted integration tests + dedicated read-only Security/Correctness Reviewer + full suite / soak verification.
- **Role separation & bounded loops:** Builders implement and fix findings inside their isolated worktree; Reviewers/Auditors/Optimizers are strictly read-only, fresh-context, and receive the role brief, `knowledge/primitives.md`, `docs/threat-model.md`, the 3-dot diff, `diff-audit.py` output, and raw verify logs directly in their prompt (never relying on link-following or builder prose). Block on `P0`/`P1` (including duplication and weak proof); cap fix loops at 2 rounds and log residual minor `P2` nits rather than spinning forever. For optimization or schema hypotheses (`knowledge/roles/optimizer.md`), `fixer.md` validates and benchmarks in isolation and hands results back for two-sided `ACCEPT`/`CUT` confirmation.

## Worktree Isolation, Coordination & Landing
- **One isolated worktree per slice:** Claim the slice in the Question Box (`python3 scripts/qbox.py claim <slug> --area <area>`) and acquire a warm slot (`WT=$(scripts/slot.sh acquire <kind>/<slug>)`) before deep edits. Target `$WT` explicitly (`git -C "$WT" ...` / `(cd "$WT" && ...)`). Never mutate the root checkout or another session's worktree.
- **Never loosen checks without explicit owner approval.** Never delete tests, add skipped/ignored markers, silence linters, or widen budgets/timeouts to get green.
- **Landing & cleanup:** Commit cleanly and run `scripts/land-slice.sh --worktree "$WT" --slug <slug> --summary "<summary>" [--qid <QID>...] --release-slot` (rebases onto `origin/main`, runs `check-fast.sh --base origin/main` once to emit the `.githooks/pre-push` SHA receipt, fast-forward pushes under lock, marks applied QIDs, releases the claim and warm slot).
- **Stay useful when blocked:** If blocked on an unsettled product/business call, post concise plain-language optioned question(s) (`python3 scripts/qbox.py ask ...`) and park cleanly via `python3 scripts/qbox.py block --task <slug> --qid <QID>... --summary "..." --worktree "$WT" --claim <slug> --park` (commits safe WIP, pushes `origin/<branch>`, releases slot/claim, and stores a 1-line resume command), then move on to unblocked P0/P1 work.

## Hygiene & Stalls
- **Backlog (`docs/backlog.md`):** Open defects and logged legacy duplication/audit items (never touch unrelated legacy code mid-feature — log it here). When fixed, move the entry to `docs/archive/backlog-closed.md` in the same PR.
- **Stalls:** Never wait blindly or write shell polling loops (hook-blocked). Investigate any job or subagent stalled >30 min and fix the root cause upstream.
- **Measured loop (when cause is uncertain):** Name metric, baseline SHA, and competing hypotheses; run the smallest bounded experiment; have an independent reader judge results before acting.

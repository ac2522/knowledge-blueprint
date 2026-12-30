# Fast Pipeline

How parallel `/build` sessions verify, land onto `main`, and keep local disk and CI costs bounded.

## Two-Tier Verification
- **Tier 1 (`./scripts/check-fast.sh --base origin/main`):** Mandatory pre-push gate enforced by `.githooks/pre-push` via `.harness-state/last-check-fast-<slot>.json` (or `$CHECK_FAST_RECEIPT`). Takes a fast non-code path (<10 s) for docs/harness-only changes (running `eval-routing.py`, `hooks_test.py`, `qbox_test.py`); on code changes runs `scripts/diff-audit.py --base origin/main --strict` plus every command listed in `harness/config.json` (`tier1_commands`), emitting a clean-HEAD SHA receipt tied to `--base`.
- **Tier 2 (Full Integration / Soak — on-demand or nightly):** Heavy end-to-end suites, slow DB migrations, load/stress benchmarks, and fuzzers stay off the per-push fast path. Run on demand for High-Risk / Core slices and on a nightly schedule so everyday iteration stays fast and CI minutes stay low.
- **CI Billing Discipline:** Agents push frequently. Keep per-push CI to fast checks (harness/lint/unit), append `[skip ci]` on pure decision-sync commits, scope `cancel-in-progress` per workflow, and run expensive suites nightly or via manual dispatch.

## Worktree Isolation & Resource Hygiene
- **Bounded warm slots (`scripts/slot.sh`):** A fixed pool of warm worktrees (`.worktrees/slot-0..N`, configured in `harness/config.json`) keeps dependency/build caches warm while capping disk usage and preventing unbounded worktree fan-out.
- **Disk & concurrency caps:** `slot.sh` enforces a minimum free disk floor (`min_free_gib` in `harness/config.json`). On a laptop, cap concurrent heavy build/test lanes to 2–3 slices and prefer AC power before heavy runs or benchmarks.
- **Park blocked work:** Waiting slices release their warm slot via `qbox.py block --park` (WIP commit + push + cleanup) so idle branches never hold slots or gigabytes of scratch artifacts.
- **Landing (`scripts/land-slice.sh`):** Rebases onto `origin/main`, runs `check-fast.sh --base origin/main` once to emit the clean receipt, fast-forward pushes under `flock`, marks applied QIDs, releases claims, and releases the slot.

## Transcript Retrospectives
- Periodically run a read-only audit across recent finished agent session logs (`~/.claude/projects/`, Codex/OMP session logs) to catch recurring harness friction: hook false-positives/bypasses, flaky wall-clock tests, stale worktrees, or repeated retry loops. Fix the upstream script/config once rather than repeating chat reminders.

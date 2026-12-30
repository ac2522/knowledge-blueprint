# Tools

Index of harness tools in this repo. Open only the manual(s) your task needs.

## Central Question Box & Decisions (Email / Microsoft Teams)
- **Question & Decision CLI (`scripts/qbox.py`):** Post plain-language blocking questions (`ask`), revise/withdraw safely (`--replaces`, `withdraw`, `reopen`), export Email/Teams digests (`digest --format email|teams`), ingest Email/Teams replies (`ingest`), query settled decisions (`search`, `unapplied`, `show`), manage slice claims (`claim`, `claims`, `release`), and park/resume blocked sessions (`block --park`, `ready`). Rules: [question routing](../questions/README.md) · [product authority](product.md).

## Verification, Hooks & Harness Evals
- **Tier-1 fast gate (`scripts/check-fast.sh`):** Fast non-code path + `diff-audit.py` + `tier1_commands` from `harness/config.json` + clean-HEAD SHA receipt checked by `.githooks/pre-push`. Details: [fast pipeline](fast-pipeline.md).
- **Diff anti-gaming & bloat audit (`scripts/diff-audit.py`):** Detects deleted tests, newly skipped/ignored tests, linter suppressions, widened timeouts, and oversized diffs across Python, TS/JS, Go, Rust, Java, and C#.
- **Deterministic harness eval (`scripts/eval-routing.py`):** Verifies `AGENTS.md` size caps (<40 lines, <=4 KB), zero dead markdown links, skill triggers, model-agnostic read-only role contracts, and hook wiring across Claude Code, Codex, and OMP (<0.2 s).
- **Cross-CLI hooks (`harness/hooks/*.py`, configured by `harness/config.json`):** `block-dangerous-cmds.py`, `protect-paths.py`, `jit-context.py`, `render-status.py`, plus self-tests (`harness/hooks/hooks_test.py`).

## Worktrees, Landing & Setup
- **Warm slots & landing (`scripts/slot.sh`, `scripts/land-slice.sh`):** Fixed warm worktree pool with disk floor and `flock`-serialized fast-forward landing. Details: [workflow](workflow.md).
- **Cross-platform bootstrap (`scripts/setup-harness.py`):** Configures `core.hooksPath`, checks/repairs CLI symlinks (with `--copy-fallback` for Windows), and runs all harness self-tests.

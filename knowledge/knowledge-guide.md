# How to Write & Structure Knowledge Docs

Context window is a scarce, expensive variable. When an agent loads too much irrelevant text, reasoning quality drops and token cost spikes. Give every agent **only the bite-size context its current task needs, and no more** — plus clear paths to go deeper on demand.

## The Layered Path Model

1. **`AGENTS.md` (universal root — strictly under 40 lines & <= 4 KB)**
   - Holds *only* rules every single agent and subagent must obey on every task, plus one-line path links to topic guides in `knowledge/` and `docs/`.
   - Never add niche rules, command cookbooks, examples, or history to `AGENTS.md`. Add a link instead.
2. **Topic guides & index pages (`knowledge/<topic>.md` — bite-size, up to ~80 lines)**
   - One focused operational guide or concise index per area (`tools.md`, `engineering.md`, `workflow.md`, `fast-pipeline.md`, `runtime.md`, `product.md`, `primitives.md`).
   - When a topic grows past ~80 lines or covers distinct sub-areas, turn `knowledge/<topic>.md` into a **short index/glossary** linking to narrower sub-docs (`docs/tools/*.md`, `knowledge/<topic>/*.md`, or focused `docs/*.md` guides).
3. **Deep references & tool manuals (`docs/tools/*.md`, `docs/decisions/`, `docs/plans/`)**
   - Loaded *only* when an agent's task specifically touches that tool or sub-area.
   - Script and CLI operational manuals belong in `docs/tools/<area>.md` and must be indexed from [tools](tools.md).

## Rules When Making a Knowledge Change

- **Audience test first: "Who reads THIS file, and does *every* reader need this sentence?"**
  - Every agent on every task -> one tight line in `AGENTS.md` (enforced by `scripts/eval-routing.py`).
  - Only some roles/tasks -> put it in the matching `knowledge/<topic>.md` (or a sub-doc linked from its index) and ensure a path reaches it from `AGENTS.md`.
- **Keep harness meta out of operational docs:** `CLAUDE.md` symlinks to `AGENTS.md`, `.agents/skills` symlinks to `.claude/skills`, `.claude/agents/*.md` symlink to `knowledge/roles/*.md`, and `.claude/settings.json` / `.codex/hooks.json` / `.omp/extensions/harness-hooks.ts` bridge to `harness/hooks/*.py`. Do not leak symlink or CLI-brand chatter into docs read by everyday builders.
- **Ethos over overfit edicts:** State the general engineering principle and *why*; reserve hard rules for true invariants enforced in code or hooks.
- **Record each rule once.** Link to the canonical doc; never copy-paste rules across files where they drift and contradict each other.
- **Keep it scannable & prune when changing.** Short imperative bullets beat prose walls. Delete or update stale rules, dead paths, and superseded workarounds in the same change.

# Portable Agent Harness Starter Kit (Claude Code · Codex · OMP)

A domain-agnostic, battle-tested starter harness and layered knowledge scaffold for running large software projects with **Claude Code (`claude`)**, **OpenAI Codex (`codex`)**, and **Oh-My-Pi (`omp`)** — with a local-first central **Question & Decision Inbox** built for **Email and Microsoft Teams** (no phone apps, no external servers).

Extracted from real-world lessons, retrospectives, and a production multi-CLI harness, generalized so you can drop it into any backend, platform, data, or engineering repository.

## What's Inside

| Layer | Files | Purpose |
|---|---|---|
| **Playbook** | `HARNESS-PLAYBOOK.md` | Every concept, rule, anti-pattern, and real failure mode distilled from building & scaling the harness — read this first to understand the *why*. |
| **Root Contract** | `AGENTS.md` (+ `CLAUDE.md -> AGENTS.md`) | Strictly `<40` lines / `<=4 KB`. Only universal rules every agent & subagent obeys on every task + links to deeper guides. |
| **Layered Knowledge** | `knowledge/*.md`, `knowledge/roles/*.md` | Bite-size topic guides (~20–60 lines) + 6 model-agnostic roles (`planner`, `implementer`, `reviewer`, `fixer`, `auditor`, `optimizer`). |
| **Project Authority** | `docs/{architecture,core-beliefs,design-decisions,threat-model,backlog}.md` | Example templates for subsystem map, ranked priorities, settled decisions (tagged Core vs. Secondary), threat model, and backlog. |
| **Central Q&A Inbox** | `scripts/qbox.py`, `questions/README.md`, `docs/decisions-settled.json` | Single CLI inbox for agent questions, slice claims, parked resume commands, and **Email / Microsoft Teams** digest export + reply ingestion. |
| **Unified 3-CLI Hooks** | `harness/config.json`, `harness/hooks/*.py`, `.claude/settings.json`, `.codex/hooks.json`, `.omp/extensions/harness-hooks.ts`, `.githooks/*` | One Python stdlib hook implementation enforcing safety (`block-dangerous-cmds`), protected paths (`protect-paths`), 1×/domain JIT context (`jit-context`), lean status (`render-status`), and pre-push verification receipts across Claude, Codex, OMP, and manual Git. |
| **Workflow & Gates** | `.claude/skills/build/SKILL.md` (+ `.agents/skills`), `scripts/{check-fast.sh,diff-audit.py,eval-routing.py,slot.sh,land-slice.sh,setup-harness.py}` | End-to-end `/build` slice skill, fast Tier-1 gate, language-agnostic diff anti-gaming audit, deterministic harness contract eval, warm worktree slots, and atomic landing. |

## 5-Minute Adoption on Your Work Laptop

1. **Copy this folder** into your target repository (or initialize a new repo from it).
2. **Edit ONE config file:** open `harness/config.json` and fill in your project's:
   - `protected_paths` (e.g., billing, prod infra, compliance rules, frozen schemas),
   - `jit_domains` (paths → canonical doc reminder when an agent first touches that area),
   - `code_file_regex` and `tier1_commands` (your repo's formatter, linter, fast unit test command).
3. **Tailor the 5 project docs** (keep them short and high-signal):
   - `AGENTS.md` (mission, core invariants — stay under 40 lines / 4 KB),
   - `docs/core-beliefs.md` (ranked priorities & locked decisions),
   - `docs/architecture.md` (high-level subsystem boundaries & planned extensions),
   - `knowledge/primitives.md` (canonical modules/helpers to reuse instead of duplicating),
   - `docs/threat-model.md` (real security, concurrency, and data-integrity boundaries).
4. **Run the setup & verification script** (pure Python 3 stdlib — zero pip installs):
   ```sh
   python3 scripts/setup-harness.py
   ```
   *(On Windows without symlink permissions, pass `python3 scripts/setup-harness.py --copy-fallback`.)*
5. **Verify everything is green:**
   ```sh
   python3 scripts/eval-routing.py
   python3 harness/hooks/hooks_test.py
   python3 scripts/qbox_test.py
   ```
6. **Start using the Email / Teams Question Box:**
   ```sh
   # Agents post blocking questions via:
   python3 scripts/qbox.py ask --title "..." --context "..." --option "..." --option "..."

   # Export open questions to paste into an email to yourself or a Teams self-chat/channel:
   python3 scripts/qbox.py digest --format teams
   python3 scripts/qbox.py digest --format email

   # Paste your Email/Teams replies back in (from file or stdin):
   python3 scripts/qbox.py ingest replies.txt

   # See every unblocked task with its 1-click resume command:
   python3 scripts/qbox.py ready
   ```

## CLI-Specific Notes (Claude Code · Codex · OMP)
- **Claude Code:** Reads `CLAUDE.md` (symlink to `AGENTS.md`), `.claude/settings.json`, `.claude/skills/`, and `.claude/agents/`.
- **Codex:** Reads `AGENTS.md`, `.agents/skills/` (symlink to `.claude/skills/`), and `.codex/hooks.json` (trust hooks once on first run via `/hooks`). Pass `knowledge/roles/*.md` explicitly when spawning subagents.
- **Oh-My-Pi (OMP):** Reads `AGENTS.md`, `.agents/skills/`, and `.omp/extensions/harness-hooks.ts` (which delegates directly to `harness/hooks/*.py`). Pass `knowledge/roles/*.md` explicitly in subagent briefs.

https://github.com/asgeirtj/system_prompts_leaks/blob/main/Google/gemini-4-hydrogen-neon-carbon.md

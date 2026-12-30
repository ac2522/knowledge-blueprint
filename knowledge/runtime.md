# Runtime

Cross-harness rules for sessions, subagents, hooks, and long jobs across **Claude Code (`claude`)**, **OpenAI Codex (`codex`)**, and **Oh-My-Pi (`omp`)**.

## Universal Rules
- **Shared skills, roles & hooks:** Active skills live in `.claude/skills/` (exposed via `.agents/skills` for Codex and OMP), canonical role briefs live in `knowledge/roles/` (symlinked into `.claude/agents/`, kept strictly model-agnostic with no hardcoded vendor model names), and canonical live lifecycle hooks live in `harness/hooks/` (configured by `harness/config.json`) — wired into all three CLIs via `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex), and `.omp/extensions/harness-hooks.ts` (OMP). Commit/push safety also runs universally via `.githooks/` (`git config core.hooksPath .githooks`).
- **Every subagent brief** states the outer goal, philosophy, and priorities, tells the subagent to read `AGENTS.md` + only the `knowledge/` docs it needs, and enforces:
  - commit/push progress cleanly inside its assigned worktree; never use bare `git stash` (shared across worktrees — use WIP commits);
  - clean up only processes/containers you started, signaling by exact PID;
  - never bypass git hooks (`--no-verify`).
- **Async waits:** Run long builds/tests asynchronously and wait reactively — never write shell polling loops (hook-blocked). Investigate stalled subagents/jobs after 25–30 m.
- **Fresh sessions over rattled contexts:** If a long session drifts or loops, commit/park WIP and start fresh with a concise handover (goal, branch/SHA, verified state, exact blocker).

## CLI-Specific Notes
- **Claude Code (`claude`):** Subagents do not inherit personal `MEMORY.md` — pass `AGENTS.md` + scoped `knowledge/` links explicitly. Use plain-text wakeup prompts (not `/slash` commands) for subagents. Headless runs: `claude -p --max-turns 100 -- "/build <target>"`; resume: `claude --resume <session-id>`.
- **Codex (`codex`):** Reads `AGENTS.md` and `.agents/skills/` natively; pass `knowledge/roles/*.md` explicitly when spawning subagents. Interactive Codex prompts to trust `.codex/hooks.json` once (`/hooks`). Headless runs: `codex exec -- "/build <target>"`; resume: `codex resume <session-id>`.
- **Oh-My-Pi (`omp`):** Reads `AGENTS.md`, `.agents/skills/`, and `.omp/extensions/harness-hooks.ts` natively; pass `knowledge/roles/*.md` explicitly when spawning subagents. Headless runs: `omp -p --auto-approve --max-time 3600 -- "/build <target>"`; resume: `omp --resume <session-id>`.

Tool index: [tools](tools.md).

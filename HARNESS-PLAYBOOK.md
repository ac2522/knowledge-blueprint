# Agent Harness & Knowledge Playbook (Claude Code · Codex · OMP)

Distilled from building, scaling, auditing, and running a multi-agent engineering harness across hundreds of parallel slices, generalized for **any large, mostly non-UI engineering project** on a work laptop running **Claude Code (`claude`)**, **OpenAI Codex (`codex`)**, and **Oh-My-Pi (`omp`)**.

---

## 1. The 10 Foundational Rules (Learned the Hard Way)

### Rule 1 — Autonomy stops where deterministic validators stop
- Subsystems with unforgiving automated feedback loops (unit/integration tests, schema invariants, fixed-workload benchmarks, static checks) thrive autonomously.
- Open-ended, unspecified, or taste-driven areas collapse when run lights-off.
- **What to do:** Build your fast local Tier-1 gate (`scripts/check-fast.sh`) and diff anti-gaming audit (`scripts/diff-audit.py`) *before* scaling parallel agents. Keep human decisions separated from machine-verified engineering.

### Rule 2 — Layered Knowledge: Context Is a Scarce, Expensive Budget
Verbose, LLM-generated, or monolithic context files *lower* task success and spike token cost. Use a strict 3-layer path model:
1. **`AGENTS.md` (strictly `<40` lines, `<=4 KB`, enforced by `eval-routing.py`):** ONLY rules every single agent and subagent must obey on every task, plus one-line pointers to deeper docs. Never put command cookbooks, examples, history, or symlink/CLI meta-chatter here.
2. **`knowledge/*.md` (~15–60 lines each):** Bite-size operational guides per area (`engineering.md`, `workflow.md`, `primitives.md`, `product.md`, `runtime.md`, `fast-pipeline.md`, `tools.md`, `knowledge-guide.md`). When a topic grows past ~80 lines, turn it into a short index pointing to Layer 3.
3. **`docs/*.md` & `docs/tools/*.md`:** Deep references opened *only* when a task touches that area (`architecture.md`, `core-beliefs.md`, `design-decisions.md`, `threat-model.md`, `decisions/`).

**Audience test on every edit:** *"Who reads THIS file, and does every single reader need this sentence?"* Say every rule once, cross-reference instead of duplicating, and delete stale rules in the same PR.

### Rule 3 — Instill Philosophy & Principles, Enforce Hard Invariants in Code
- **Never overfit prose rules** to one bug, one line-count threshold, or one wording complaint. State the upstream engineering principle and *why* it matters (e.g., "split modules when they stop being easy to reason about in isolation", not an arbitrary fixed line count that breaks on legitimate exceptions).
- **Never rely on prose for invariants that cannot bend.** If something must never happen (editing frozen prod/billing paths, pushing untested code to `main`, deleting tests to get green, running `rm -rf` outside scratch, shell busy-poll loops), enforce it mechanically via hooks (`.githooks/`, `harness/hooks/`, `diff-audit.py`, `eval-routing.py`).

### Rule 4 — Diagnose First, Never Overfit, Never Stall
- **Owner feedback is often a symptom or feeling, not the literal fix.** Diagnose the underlying root cause, state the small fix in 2–3 lines, and execute.
- **Answers and feedback are approval to execute and land.** One of the biggest real-world frustrations is answering an agent's question or reporting a bug, only for the agent to reply *"Want me to go ahead and implement this?"* Bake into `AGENTS.md` and `/build`: an answered question or owner bug report is explicit approval to implement, verify, and land immediately (ask again only if genuinely ambiguous).

### Rule 5 — Prevent Flat-Weighting & Recency Bias in Decisions
- Agents read flat decision logs (`decisions-settled.json` / `design-decisions.md`) and suffer severe recency bias: a **1% rare edge case** discussed yesterday looks just as important as a **95% core flow**, causing agents to bloat architectures or APIs around edge cases.
- **Fix:**
  1. Maintain a **ranked** `docs/core-beliefs.md` ("When goals collide, the higher rank wins").
  2. Tag settled decisions in `docs/design-decisions.md` and `qbox.py` as **`[CORE]`** vs **`[SECONDARY / EDGE-CASE]`** so builders size their implementation proportionally.
  3. Never extend an owner's words beyond the context they were stated in — apply strictly where stated.

### Rule 6 — One Canonical Harness, Thin Adapters Per CLI (Zero Vendor Lock-In)
On a laptop using **Claude Code + Codex + OMP**, do **not** maintain three diverging copies of instructions, skills, roles, or hooks:

| Concept | Canonical Source of Truth | Claude Code | Codex | OMP (Oh-My-Pi) |
|---|---|---|---|---|
| Root rules | `AGENTS.md` | `CLAUDE.md -> AGENTS.md` | Reads `AGENTS.md` natively | Reads `AGENTS.md` natively |
| Skills | `.claude/skills/<name>/SKILL.md` | Reads `.claude/skills/` natively | `.agents/skills -> ../.claude/skills` | `.agents/skills -> ../.claude/skills` |
| Roles | `knowledge/roles/*.md` (model-agnostic!) | `.claude/agents/*.md -> ../../knowledge/roles/*.md` | Pass role file explicitly in subagent prompt | Pass role file explicitly in subagent prompt |
| Live hooks | `harness/hooks/*.py` + `harness/config.json` | `.claude/settings.json` | `.codex/hooks.json` | `.omp/extensions/harness-hooks.ts` |
| Git gates | `.githooks/{pre-commit,pre-push,post-merge}` | Enforced via `core.hooksPath` | Enforced via `core.hooksPath` | Enforced via `core.hooksPath` |

- **Never hardcode vendor model names** (`model: opus`, etc.) in role briefs or docs. `scripts/eval-routing.py` actively blocks hardcoded models and verifies all three CLI hook configs stay wired to valid scripts.

### Rule 7 — Role Separation, Proportional Tiers & Hostile Read-Only Review
Not every change needs the same ceremony, and builders must not grade their own homework:
- **Bug / Small Fix:** Fail-first test + Tier-1 `check-fast.sh`. No heavy spec or multi-round ceremony.
- **Feature Slice:** Lean spec (if non-trivial) + builder + `check-fast.sh` + `diff-audit.py` + fresh read-only `reviewer.md`.
- **High-Risk / Core Slice** (storage/migrations, auth/security, financial/ledger, shared contracts): Fail-first test + `check-fast.sh` + dedicated read-only security/correctness `reviewer.md` + Tier-2 full soak.
- **Hostile Reviewer contract (`knowledge/roles/reviewer.md`):**
  - Strictly read-only (`Read, Grep, Glob` only — zero write or shell tools).
  - **Narrative-stripped:** ignore builder prose/summaries; pass the raw 3-dot `git diff`, `diff-audit.py` receipt, raw test/benchmark logs, and `knowledge/primitives.md` directly in the prompt (never rely on subagents following links).
  - **Receipts BEFORE verdict:** must cite `file:line` or log evidence for every check before writing `VERDICT: PASS | FAIL` on the last line.
  - **P0/P1 block; P2 never stalls:** cap fix loops at 2 rounds and log residual P2 nits.
  - **Calibrate with real escaped bugs:** add every real bug that escapes review into `reviewer.md`'s "Concrete Real Escaped Bugs" section so review quality compounds over time.
- **Validate-first Fixer (`knowledge/roles/fixer.md`) & Two-Sided Optimizer (`knowledge/roles/optimizer.md`):**
  - Fixers treat findings as *hypotheses* to verify — dispute false positives with counterexamples instead of blindly editing.
  - Optimizers propose falsifiable hypotheses; if an isolated test/benchmark shows negligible gain or added complexity, `CUT` it cleanly.
- **Provenance-first Auditor (`knowledge/roles/auditor.md`):**
  - Before calling any module "dead code", always run `git log` to trace why it exists and check all callers.

### Rule 8 — Central Async Question Box (Email & Microsoft Teams Workflow)
Real failure modes observed across dozens of parallel sessions:
1. **Chat-only questions go dark:** Agents ask *"Should I do X or Y?"* in one of 6 terminal tabs and stall silently for days.
2. **Jargon-heavy questions waste human time:** Agents write PR-style titles (`PQ-045 / GET /v2/sync_delta`), forcing you to spend 20 minutes reconstructing context when reading hours later between meetings.
3. **Silent question deletion / overwrite:** One agent "cleaned up" open questions by deleting them with zero trace, losing real owner decisions.
4. **Unsolicited scope creep:** Agents built full specs/prototypes for random unrequested ideas instead of pitching a short text list first.
5. **Tied-up worktrees/slots while waiting:** Blocked agents held disk space and warm slots for days instead of parking cleanly.

**How `scripts/qbox.py` solves all five on a work laptop (no phone, no external server):**
- **Single local CLI inbox:** Agents NEVER ask blocking decisions only in chat — they run `python3 scripts/qbox.py ask` + `qbox.py block --park`, then move on to unblocked work.
- **Cold-reader plain language:** Questions must be answerable in 30 seconds cold from an email or Teams message (plain business/user terms, 1–2 line recap of prior rulings, 2–4 concrete options `A/B/C`, optional diagram/table only when genuinely needed).
- **Safe, auditable lifecycle:** `withdraw --reason` never hard-deletes (reversible via `reopen`); `--id Q0004 --replaces "<old title>"` edits in place with history; `--amend` lets you correct an earlier answer and immediately marks it `unapplied` again.
- **Zero-IT-friction Email & Teams round-trip:**
  1. **Export:** Run `python3 scripts/qbox.py digest --format teams` (or `--format email`) to copy/save a clean, scannable batch of open questions with a bottom reply template. Paste into a Teams self-chat/channel or email to yourself.
  2. **Answer asynchronously:** Reply in Teams or Email from wherever you work:
     ```text
     Q0001: A - make the timeout configurable per tenant
     Q0002: B
     Q0003: Neither - keep existing behavior for v1, revisit in Q3
     ```
  3. **Ingest:** Paste your reply block into `python3 scripts/qbox.py ingest` (tolerant of email `>` quotes, Teams timestamps/names, and multi-line notes). It updates `docs/decisions-settled.json` and immediately prints every newly unblocked task + its exact resume command (`claude --resume <id>` / `codex resume <id>` / `omp --resume <id>` or branch fallback).
- **Token-efficient lookup:** Agents NEVER read `docs/decisions-settled.json` raw into context — they query `qbox.py search <keywords>` or `qbox.py unapplied`.

### Rule 9 — Worktree Isolation, Bounded Concurrency & Cheap CI
- **Never share build/work dirs across concurrent agents:** Each parallel slice runs in its own isolated git worktree under `.worktrees/` using a bounded pool of **warm slots** (`scripts/slot.sh`, default `slot-0..3`) so you keep build caches warm *without* unbounded disk explosion.
- **Park blocked work:** When blocked on an owner question, `qbox.py block --park` commits safe WIP, pushes the branch, releases the slot, and stores the session resume command — zero idle slots, zero lost work.
- **Enforce disk & concurrency ceilings:** `slot.sh` refuses new slots below a free-disk floor (`min_free_gib` in `harness/config.json`). Run 2–3 concurrent feature lanes max on a laptop so CPU/thermals/RAM don't thrash.
- **Split CI so agents don't burn minutes:** Agents push frequently. Keep per-push CI ultra-cheap (fast harness/lint/unit job only, ~30s), append `[skip ci]` on pure doc/decision sync commits, and move heavy integration/soak suites to nightly or manual dispatch.
- **Deterministic landing (`scripts/land-slice.sh`):** Rebase onto `origin/main` → run `check-fast.sh` once (emitting a clean-HEAD SHA receipt checked by `.githooks/pre-push`) → `flock`-serialized fast-forward push → mark QIDs applied → release slot.

### Rule 10 — Close the Loop With Periodic Transcript Retrospectives
Every week (or after any painful multi-agent run), spawn a fresh read-only auditor over recent finished agent transcripts:
- **Claude Code:** `~/.claude/projects/<repo-slug>/*.jsonl`
- **Codex / OMP:** local session logs in `~/.codex/` / `~/.omp/` (or wherever your work laptop stores them)

Look for **recurring systemic friction**:
- Hook false positives (blocking safe cleanup) or bypasses (e.g., `sleep 0.9` in an `until` loop defeating a `sleep >= 30` check).
- Flaky wall-clock tests breaking Tier-1 gates under load (move strict timing gates to isolated perf benches).
- Stale build artifacts or leaked slots/claims.
- Missing tests in `check-fast` that allowed broken code onto `main`.

Fix the **upstream harness/script once** instead of repeating reminders in chat.

---

## 2. Operational Rhythms on a Work Laptop (Claude · Codex · OMP)

### Suggested Session Topology (No AGY Needed)
- **1 Coordinator session** (Claude or Codex, interactive): tracks priorities, runs `qbox.py digest` / `qbox.py ingest`, spawns or hands off 1-paragraph slice briefs, resolves collisions, and runs periodic retrospectives.
- **2–3 Focused Builder lanes** (Claude, Codex, or OMP in separate worktree slots via `/build <target>`): each claims a disjoint area (`qbox.py claim`), works in `.worktrees/slot-N`, gets reviewed by a fresh read-only reviewer, and lands via `scripts/land-slice.sh`.
- **Fresh-session rule:** When a session drifts, loops, or bloats past useful context, don't argue with a rattled context — commit/park WIP, write a 5-line handover (goal, current branch/SHA, what's verified, exact blocker), and start a fresh session.

### Cross-CLI Quick Reference
- **Claude Code:**
  - Interactive: `claude` → `/build <target>`
  - Headless: `claude -p --max-turns 100 -- "/build <target>"`
  - Resume parked task: `claude --resume <session-id>`
- **Codex:**
  - First-time hook trust: run `/hooks` once inside interactive Codex to trust `.codex/hooks.json`.
  - Headless: `codex exec -- "/build <target>"` (add `--dangerously-bypass-hook-trust` only in trusted automation).
  - Resume parked task: `codex resume <session-id>`
- **OMP (Oh-My-Pi):**
  - Extension auto-loads from `.omp/extensions/harness-hooks.ts`.
  - Headless: `omp -p --auto-approve --max-time 3600 -- "/build <target>"`
  - Resume parked task: `omp --resume <session-id>`

### Optional Automation Without Phone Access
- **Email / Teams notification hook:** `qbox.py` stays 100% local by default (safe for strict corporate environments). If your company allows local Power Automate webhooks, Teams Incoming Webhooks, or local `mailx`/Outlook COM/AppleScript drafts, wrap `python3 scripts/qbox.py digest --format teams --unsent` in a tiny local cron/Task Scheduler script — zero changes to `qbox.py` needed.
- **Two-layer watchdog (0-token Layer 1):** If you ever run overnight/unattended batches on your laptop (plugged into AC power!), always use a **0-token Python gate** first (checks disk floor, active slots, running `claude`/`codex`/`omp` PIDs, and `qbox.py ready`) and only launch an agent when a slot is genuinely idle or a task is ready to resume. Include a 1-file kill switch (e.g., `touch .harness-state/autopilot.pause`).

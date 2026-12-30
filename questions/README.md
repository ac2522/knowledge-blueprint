# Owner Decisions & Question Routing (Email / Microsoft Teams)

Check `docs/core-beliefs.md`, `docs/design-decisions.md`, and `python3 scripts/qbox.py search <keywords>` before asking. Search synonyms before declaring a question missing.

## When to Ask
Ask **only** when an unresolved choice changes a consequential product outcome, external/API/data compatibility commitment, security/compliance boundary, or explicitly reserved owner decision. State the principle and the exact engineering action blocked by it.

Never route technical decisions to the owner: test/gate topology, harness design, build/CI config, refactors, library choices within constraints, or defect fixes belong to agents. Prefer the reversible option and record it.

## How to Ask (Cold-Reader Email / Teams Rubric)
- **Never ask blocking questions only in terminal chat** — they disappear across multiple sessions. Always register via `python3 scripts/qbox.py ask`.
- **Never re-ask a settled topic.** If an earlier answer covers the principle, build from it and record reversible defaults.
- **Write for a cold reader returning hours later via Email or Microsoft Teams:**
  - Use plain business/user language — **no raw code identifiers, file paths, internal endpoints, ticket codes, or raw QID chains**.
  - Briefly recap any relevant prior ruling in plain words (*"Earlier you decided..."*).
  - State in 1–2 short sentences what situation this is and what the choice decides.
  - Provide 2–4 concrete options (`--option "..."`, put your recommended default first with `(Recommended)`). Free-form notes are always supported on reply — never add an `"Other"` option.
  - Tag `--priority core` or `--priority detail` so builders weight the answer proportionally.
- **Artifacts only when genuinely needed; brainstorms as text first:** Attach `--artifact <path>` only for schemas, diagrams, or tables that genuinely require visual comparison. Pitch speculative ideas as short text lists — never build code or specs for unrequested ideas before the owner picks them.
- **Safe edits & withdrawals:** To revise an open question in place without losing history, pass `--id <QID> --replaces "<its current title>"`. To close a question that no longer applies, run `python3 scripts/qbox.py withdraw <QID> --reason "..."` (never hard-deleted; reversible via `reopen`).
- **Park instead of stalling:** Register waiting work via `python3 scripts/qbox.py block --task <slug> --qid <QID>... --summary "..." --worktree "$WT" --claim <slug> --park`, then pick up unblocked work.

## Owner Email / Teams Round-Trip
1. **Export open questions:**
   ```sh
   python3 scripts/qbox.py digest --format teams   # or --format email / --format md
   ```
   Copy into an email to yourself or a Microsoft Teams self-chat / private channel.
2. **Reply asynchronously** (in Teams or Email):
   ```text
   Q0001: A - make the retry cap configurable per tenant
   Q0002: B
   ```
3. **Ingest replies back into the repo:**
   ```sh
   python3 scripts/qbox.py ingest replies.txt      # or pipe from clipboard / stdin
   python3 scripts/qbox.py ready                   # prints 1-click resume commands for unblocked sessions
   ```
4. **On answer:** Answering is explicit approval to act — implement the decision, promote durable rules into `docs/design-decisions.md` (tagged `[CORE]` or `[SECONDARY / EDGE-CASE]`), reconcile contradicted docs, cite the QID in the commit message, and mark applied (`python3 scripts/qbox.py applied <QID>`).

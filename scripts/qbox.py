#!/usr/bin/env python3
"""Central Async Question & Decision Box CLI (Email & Microsoft Teams friendly).

Pure Python 3 stdlib, 100% local-first (zero external servers or phone apps).
Stores ephemeral open questions, slice claims, and parked blocked tasks in
`<repo>/.harness-state/inbox.json` (or `$QBOX_DIR/inbox.json`) and durable
settled answers in `<repo>/docs/decisions-settled.json`.

Core workflows:
  # 1. Agent posts a plain-language blocking question (never chat-only):
  python3 scripts/qbox.py ask --title "..." --context "..." --option "..." --option "..."

  # 2. Agent parks blocked work & records 1-click resume metadata:
  python3 scripts/qbox.py block --task <slug> --qid Q0001 --summary "..." [--worktree <wt>] [--park]

  # 3. Owner exports open questions for Email or Microsoft Teams:
  python3 scripts/qbox.py digest --format teams   # or --format email / --format md

  # 4. Owner pastes Email / Teams reply block back in:
  python3 scripts/qbox.py ingest replies.txt      # or stdin

  # 5. Check ready-to-resume sessions or query settled decisions without loading JSON raw:
  python3 scripts/qbox.py ready
  python3 scripts/qbox.py unapplied
  python3 scripts/qbox.py search <keywords>...
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None  # type: ignore[assignment]

QID_RE = re.compile(r"^Q(\d{4,6})$", re.IGNORECASE)
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
REPLY_HEADER_RE = re.compile(r"^\s*(?:>\s*)*(?:[-*]\s*)?\[?(Q\d{4,6})\]?\s*[:=\-]\s*(.*)$", re.IGNORECASE)
LETTER_OPT_RE = re.compile(r"^([A-Za-z])(?:\s*[\)\.\:\-]\s*|\s+-\s+|\s+|$)(.*)$", re.DOTALL)
NUMBER_OPT_RE = re.compile(r"^(\d+)(?:\s*[\)\.\:\-]\s*|\s+-\s+|\s+|$)(.*)$", re.DOTALL)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_repo_root() -> Path:
    try:
        common = subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if common:
            p = Path(common).resolve()
            if p.name == ".git":
                return p.parent
            return p.parent
    except Exception:
        pass
    return Path(__file__).resolve().parent.parent


def _paths(state_dir_arg: str | None, settled_arg: str | None) -> tuple[Path, Path, Path]:
    root = _find_repo_root()
    state_dir = Path(state_dir_arg or os.environ.get("QBOX_DIR") or (root / ".harness-state")).expanduser()
    inbox_path = state_dir / "inbox.json"
    settled_path = Path(settled_arg or os.environ.get("QBOX_SETTLED_FILE") or (root / "docs" / "decisions-settled.json")).expanduser()
    return root, inbox_path, settled_path


@contextlib.contextmanager
def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    lp = path.parent / f".{path.name}.lock"
    fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_inbox(path: Path) -> dict[str, Any]:
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("schema_version", 1)
            data.setdefault("next_id", 1)
            data.setdefault("questions", {})
            data.setdefault("blocked", {})
            data.setdefault("claims", {})
            return data
    return {"schema_version": 1, "next_id": 1, "questions": {}, "blocked": {}, "claims": {}}


def _load_settled(path: Path) -> dict[str, Any]:
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("schema_version", 1)
            data.setdefault("answers", {})
            return data
    return {"schema_version": 1, "answers": {}}


def _norm_qid(raw: str) -> str:
    m = QID_RE.match(raw.strip())
    if not m:
        raise ValueError(f"invalid QID '{raw}' (expected Q0001)")
    return f"Q{int(m.group(1)):04d}"


def _next_qid(inbox: dict[str, Any], settled: dict[str, Any]) -> str:
    max_num = int(inbox.get("next_id") or 1) - 1
    for qid in (*inbox.get("questions", {}).keys(), *settled.get("answers", {}).keys()):
        m = QID_RE.match(str(qid))
        if m:
            max_num = max(max_num, int(m.group(1)))
    nxt = max_num + 1
    inbox["next_id"] = nxt + 1
    return f"Q{nxt:04d}"


def _detect_session(provider: str | None, session_id: str | None, resume_cmd: str | None) -> dict[str, str]:
    prov = (provider or "").strip().lower()
    sid = (session_id or "").strip()
    rcmd = (resume_cmd or "").strip()

    if not prov:
        if os.environ.get("CLAUDECODE") == "1" or os.environ.get("CLAUDE_CODE_SESSION_ID"):
            prov = "claude"
        elif os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID"):
            prov = "codex"
        elif os.environ.get("OMP_SESSION_ID"):
            prov = "omp"
    if not sid:
        if prov == "claude":
            sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
        elif prov == "codex":
            sid = (os.environ.get("CODEX_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or "").strip()
        elif prov == "omp":
            sid = os.environ.get("OMP_SESSION_ID", "").strip()
    if sid and not SAFE_SESSION_ID_RE.match(sid):
        sid = ""
    if not rcmd and prov and sid:
        if prov == "claude":
            rcmd = f"claude --resume {sid}"
        elif prov == "codex":
            rcmd = f"codex resume {sid}"
        elif prov == "omp":
            rcmd = f"omp --resume {sid}"
    return {"provider": prov, "session_id": sid, "resume_cmd": rcmd}


def _refresh_blocked_statuses(inbox: dict[str, Any], settled: dict[str, Any]) -> list[str]:
    answers = settled.get("answers") or {}
    newly_ready: list[str] = []
    for task_id, rec in sorted((inbox.get("blocked") or {}).items()):
        if not isinstance(rec, dict) or rec.get("status") == "acked":
            continue
        qids = list(rec.get("qids") or [])
        if qids and all(q in answers for q in qids):
            if rec.get("status") != "ready":
                rec["status"] = "ready"
                rec["ready_at"] = _now_iso()
                newly_ready.append(task_id)
        else:
            rec["status"] = "waiting"
    return newly_ready


def _resolve_option(raw_val: str, options: list[str]) -> tuple[str, str]:
    """Map 'A - note', '2: note', or freeform text to (choice_text, note_text)."""
    s = raw_val.strip()
    if not s:
        return "", ""
    if options:
        ml = LETTER_OPT_RE.match(s)
        if ml:
            letter = ml.group(1).upper()
            rest = ml.group(2).strip().lstrip("-:").strip()
            idx = ord(letter) - ord("A")
            # Treat single-letter prefix as option selection when the token was a standalone letter
            # (e.g. "A", "A)", "A - note", "A: note") rather than a word like "Always ...".
            tok_end = len(ml.group(1))
            if 0 <= idx < len(options) and (tok_end == len(s) or s[tok_end] in " ).:-"):
                return options[idx], rest
        mn = NUMBER_OPT_RE.match(s)
        if mn:
            num = int(mn.group(1))
            rest = mn.group(2).strip().lstrip("-:").strip()
            if 1 <= num <= len(options):
                return options[num - 1], rest
    return s, ""


def parse_reply_text(text: str) -> list[tuple[str, str]]:
    """Parse Email / Teams reply blocks into [(QID, raw_reply_text), ...].

    Tolerant of email `>` quote lines, Teams sender/timestamp noise, bullets,
    and multi-line continuation notes under a `Q0001: ...` header.
    """
    results: list[tuple[str, str]] = []
    cur_qid: str | None = None
    cur_lines: list[str] = []

    def _flush() -> None:
        nonlocal cur_qid, cur_lines
        if cur_qid is not None:
            joined = "\n".join(ln.strip() for ln in cur_lines if ln.strip()).strip()
            if joined:
                results.append((cur_qid, joined))
        cur_qid = None
        cur_lines = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        # Skip common email reply separator footers
        if re.match(r"^(?:On .+ wrote:|From:|Sent:|Subject:|-----Original Message-----|__+)$", line, re.IGNORECASE):
            _flush()
            continue
        m = REPLY_HEADER_RE.match(raw_line)
        if m:
            _flush()
            cur_qid = _norm_qid(m.group(1))
            body = m.group(2).strip()
            if body:
                cur_lines.append(body)
            continue
        if cur_qid is not None:
            if not line:
                _flush()
            elif not line.startswith(">"):
                cur_lines.append(line)
    _flush()
    return results


def _apply_answer(
    inbox: dict[str, Any],
    settled: dict[str, Any],
    qid: str,
    choice: str,
    note: str,
    *,
    amend: bool = False,
) -> dict[str, Any]:
    q = (inbox.get("questions") or {}).get(qid)
    prev = (settled.get("answers") or {}).get(qid)
    if prev and not amend and (not q or q.get("status") != "open"):
        raise ValueError(f"{qid} is already answered (pass --amend to update an existing answer)")
    title = (q or {}).get("title") or (prev or {}).get("title") or ""
    priority = (q or {}).get("priority") or (prev or {}).get("priority") or "core"
    rec = {
        "title": title,
        "priority": priority,
        "choice": choice.strip(),
        "note": note.strip(),
        "answered_at": _now_iso(),
        "unapplied": True,
    }
    if prev:
        hist = list(prev.get("history") or [])
        hist.append({k: prev.get(k) for k in ("choice", "note", "answered_at")})
        rec["history"] = hist
    settled["answers"][qid] = rec
    if isinstance(q, dict):
        q["status"] = "answered"
        q["answered_at"] = rec["answered_at"]
    return rec


def cmd_ask(args: argparse.Namespace, inbox_path: Path, settled_path: Path) -> int:
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        settled = _load_settled(settled_path)
        opts = [o.strip() for o in (args.option or []) if o.strip()]
        if len(opts) < 2:
            print("ERROR: provide at least two concrete --option choices", file=sys.stderr)
            return 2

        if args.id:
            qid = _norm_qid(args.id)
            existing = inbox["questions"].get(qid)
            if not existing:
                print(f"ERROR: cannot revise {qid}: not found", file=sys.stderr)
                return 1
            if existing.get("status") != "open":
                print(f"ERROR: cannot revise {qid}: status is {existing.get('status')!r}", file=sys.stderr)
                return 1
            if not args.replaces or args.replaces.strip() != str(existing.get("title") or "").strip():
                print(
                    f"ERROR: --replaces must match current title of {qid} exactly to prevent accidental overwrite: "
                    f"{existing.get('title')!r}",
                    file=sys.stderr,
                )
                return 2
            revs = list(existing.get("revisions") or [])
            revs.append({
                "title": existing.get("title"),
                "context": existing.get("context"),
                "options": existing.get("options"),
                "replaced_at": _now_iso(),
            })
            existing.update({
                "title": args.title.strip(),
                "context": args.context.strip(),
                "options": opts,
                "priority": args.priority,
                "artifacts": list(args.artifact or []),
                "updated_at": _now_iso(),
                "digest_sent_at": None,
                "revisions": revs,
            })
            _atomic_write_json(inbox_path, inbox)
            print(f"Updated {qid}: {existing['title']}")
            return 0

        qid = _next_qid(inbox, settled)
        inbox["questions"][qid] = {
            "id": qid,
            "title": args.title.strip(),
            "context": args.context.strip(),
            "options": opts,
            "priority": args.priority,
            "artifacts": list(args.artifact or []),
            "status": "open",
            "created_at": _now_iso(),
            "digest_sent_at": None,
        }
        _atomic_write_json(inbox_path, inbox)
        print(f"Created {qid}: {args.title.strip()}")
        return 0


def cmd_withdraw(args: argparse.Namespace, inbox_path: Path) -> int:
    reason = args.reason.strip()
    if not reason:
        print("ERROR: --reason is required when withdrawing a question", file=sys.stderr)
        return 2
    qid = _norm_qid(args.qid)
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        q = inbox["questions"].get(qid)
        if not q:
            print(f"ERROR: question not found: {qid}", file=sys.stderr)
            return 1
        q["status"] = "withdrawn"
        q["withdrawn_reason"] = reason
        q["withdrawn_at"] = _now_iso()
        _atomic_write_json(inbox_path, inbox)
    print(f"Withdrew {qid} (recoverable via `qbox.py reopen {qid}`): {reason}")
    return 0


def cmd_reopen(args: argparse.Namespace, inbox_path: Path) -> int:
    qid = _norm_qid(args.qid)
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        q = inbox["questions"].get(qid)
        if not q:
            print(f"ERROR: question not found: {qid}", file=sys.stderr)
            return 1
        q["status"] = "open"
        q["reopened_at"] = _now_iso()
        q["digest_sent_at"] = None
        _atomic_write_json(inbox_path, inbox)
    print(f"Reopened {qid}: {q.get('title')}")
    return 0


def cmd_digest(args: argparse.Namespace, inbox_path: Path) -> int:
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        open_qs = [
            (qid, q)
            for qid, q in sorted(inbox["questions"].items())
            if isinstance(q, dict) and q.get("status") == "open"
        ]
        if args.unsent:
            open_qs = [(qid, q) for qid, q in open_qs if not q.get("digest_sent_at")]
        if not open_qs:
            print("(no open questions to export)")
            return 0

        lines: list[str] = []
        if args.format == "email":
            lines.append(f"Subject: [Decisions Needed] {len(open_qs)} open question(s) ({dt.date.today().isoformat()})")
            lines.append("")
            lines.append("Reply with the QID and option letter + any note (e.g. `Q0001: A - note`).")
            lines.append("")
        elif args.format == "teams":
            lines.append(f"**Decisions Needed ({len(open_qs)} open)** — reply with `Qxxxx: A - optional note`")
            lines.append("")
        else:
            lines.append(f"# Open Questions ({len(open_qs)})")
            lines.append("")

        for qid, q in open_qs:
            tag = "[CORE]" if q.get("priority", "core") == "core" else "[EDGE-CASE]"
            if args.format == "teams":
                lines.append(f"---")
                lines.append(f"**[{qid}] {tag} {q['title']}**")
            elif args.format == "md":
                lines.append(f"## [{qid}] {tag} {q['title']}")
            else:
                lines.append(f"[{qid}] {tag} {q['title']}")
            lines.append(q["context"])
            for idx, opt in enumerate(q.get("options") or []):
                letter = chr(ord("A") + idx)
                lines.append(f"  {letter}) {opt}")
            for art in q.get("artifacts") or []:
                lines.append(f"  Ref: {art}")
            lines.append("")

        lines.append("--- Copy-paste reply template ---")
        for qid, _ in open_qs:
            lines.append(f"{qid}: ")

        output = "\n".join(lines) + "\n"
        if args.mark_sent:
            ts = _now_iso()
            for qid, _ in open_qs:
                inbox["questions"][qid]["digest_sent_at"] = ts
            _atomic_write_json(inbox_path, inbox)

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
        print(f"Wrote {len(open_qs)} question(s) to {args.out}")
    else:
        sys.stdout.write(output)
    return 0


def cmd_answer(args: argparse.Namespace, inbox_path: Path, settled_path: Path) -> int:
    qid = _norm_qid(args.qid)
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        settled = _load_settled(settled_path)
        q = inbox["questions"].get(qid) or {}
        choice, inline_note = _resolve_option(args.choice, list(q.get("options") or []))
        note = " ".join(x for x in (inline_note, (args.note or "").strip()) if x).strip()
        try:
            rec = _apply_answer(inbox, settled, qid, choice, note, amend=args.amend)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        newly_ready = _refresh_blocked_statuses(inbox, settled)
        _atomic_write_json(inbox_path, inbox)
        _atomic_write_json(settled_path, settled)
    print(f"Recorded {qid}: choice={rec['choice']!r}" + (f" note={rec['note']!r}" if rec["note"] else ""))
    for tid in newly_ready:
        b = inbox["blocked"][tid]
        rcmd = b.get("resume_cmd") or f"git checkout {b.get('branch') or '<branch>'}"
        print(f"READY TO RESUME [{tid}]: {rcmd}")
    return 0


def cmd_ingest(args: argparse.Namespace, inbox_path: Path, settled_path: Path) -> int:
    if args.file and args.file != "-":
        raw = Path(args.file).read_text(encoding="utf-8")
    else:
        raw = sys.stdin.read()
    parsed = parse_reply_text(raw)
    if not parsed:
        print("ERROR: no `Qxxxx: <answer>` lines found in input", file=sys.stderr)
        return 1

    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        settled = _load_settled(settled_path)
        applied_rows: list[str] = []
        for qid, val in parsed:
            q = inbox["questions"].get(qid) or {}
            choice, note = _resolve_option(val, list(q.get("options") or []))
            if args.dry_run:
                applied_rows.append(f"[dry-run] {qid} -> choice={choice!r}" + (f" note={note!r}" if note else ""))
                continue
            rec = _apply_answer(inbox, settled, qid, choice, note, amend=True)
            applied_rows.append(f"Recorded {qid} -> choice={rec['choice']!r}" + (f" note={rec['note']!r}" if rec["note"] else ""))

        newly_ready: list[str] = []
        if not args.dry_run:
            newly_ready = _refresh_blocked_statuses(inbox, settled)
            _atomic_write_json(inbox_path, inbox)
            _atomic_write_json(settled_path, settled)

    for row in applied_rows:
        print(row)
    for tid in newly_ready:
        b = inbox["blocked"][tid]
        rcmd = b.get("resume_cmd") or f"git checkout {b.get('branch') or '<branch>'}"
        print(f"READY TO RESUME [{tid}]: {rcmd}  ({b.get('summary', '')})")
    return 0


def _park_worktree(wt: Path, qids: list[str], root: Path) -> tuple[str, str]:
    """Commit tracked/safe WIP cleanly and push branch so the slot can be released."""
    branch = subprocess.check_output(["git", "-C", str(wt), "symbolic-ref", "--short", "HEAD"], text=True).strip()
    if branch in ("main", "master"):
        raise RuntimeError(f"refusing to park main branch in {wt}")
    status = subprocess.check_output(["git", "-C", str(wt), "status", "--porcelain"], text=True).strip()
    if status:
        subprocess.check_call(["git", "-C", str(wt), "add", "-u"])
        msg = f"wip(blocked {','.join(qids)}): park worktree awaiting owner decision"
        subprocess.check_call(["git", "-C", str(wt), "commit", "--allow-empty", "-m", msg])
    sha = subprocess.check_output(["git", "-C", str(wt), "rev-parse", "HEAD"], text=True).strip()
    # Push if remote 'origin' exists
    remotes = subprocess.check_output(["git", "-C", str(wt), "remote"], text=True).splitlines()
    if "origin" in remotes:
        subprocess.check_call(["git", "-C", str(wt), "push", "-u", "origin", branch])
    slot_sh = root / "scripts" / "slot.sh"
    if slot_sh.is_file() and wt.name.startswith("slot-"):
        subprocess.run(["bash", str(slot_sh), "release", str(wt)], check=False)
    return branch, sha


def cmd_block(args: argparse.Namespace, root: Path, inbox_path: Path, settled_path: Path) -> int:
    if not SLUG_RE.match(args.task):
        print(f"ERROR: invalid --task slug: {args.task!r}", file=sys.stderr)
        return 2
    qids = [_norm_qid(q) for q in args.qid]
    sess = _detect_session(args.provider, args.session_id, args.resume_cmd)
    branch = (args.branch or "").strip()
    parked_sha = ""
    if args.worktree:
        wt = Path(args.worktree).resolve()
        if not branch:
            try:
                branch = subprocess.check_output(["git", "-C", str(wt), "symbolic-ref", "--short", "HEAD"], text=True).strip()
            except Exception:
                branch = ""
        if args.park:
            branch, parked_sha = _park_worktree(wt, qids, root)

    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        settled = _load_settled(settled_path)
        inbox["blocked"][args.task] = {
            "task": args.task,
            "qids": qids,
            "summary": args.summary.strip(),
            "branch": branch,
            "parked_commit": parked_sha,
            "provider": sess["provider"],
            "session_id": sess["session_id"],
            "resume_cmd": sess["resume_cmd"],
            "status": "waiting",
            "blocked_at": _now_iso(),
        }
        if args.claim:
            inbox["claims"].pop(args.claim, None)
        _refresh_blocked_statuses(inbox, settled)
        _atomic_write_json(inbox_path, inbox)
    print(f"Parked task '{args.task}' waiting on {', '.join(qids)}" + (f" (branch={branch})" if branch else ""))
    return 0


def cmd_ready(args: argparse.Namespace, inbox_path: Path, settled_path: Path) -> int:
    inbox = _load_inbox(inbox_path)
    settled = _load_settled(settled_path)
    _refresh_blocked_statuses(inbox, settled)
    rows = [b for _, b in sorted(inbox["blocked"].items()) if isinstance(b, dict) and b.get("status") == "ready"]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print("(no ready-to-resume tasks)")
        return 0
    for b in rows:
        rcmd = b.get("resume_cmd") or f"scripts/slot.sh acquire origin/{b.get('branch') or '<branch>'}"
        print(f"{b['task']} | qids={','.join(b.get('qids') or [])} | resume: {rcmd} | {b.get('summary', '')}")
    return 0


def cmd_ack(args: argparse.Namespace, inbox_path: Path) -> int:
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        b = inbox["blocked"].get(args.task)
        if not b:
            print(f"ERROR: blocked task not found: {args.task}", file=sys.stderr)
            return 1
        b["status"] = "acked"
        b["acked_at"] = _now_iso()
        _atomic_write_json(inbox_path, inbox)
    print(f"Acknowledged task '{args.task}'")
    return 0


def cmd_claim(args: argparse.Namespace, inbox_path: Path) -> int:
    if not SLUG_RE.match(args.slug):
        print(f"ERROR: invalid claim slug: {args.slug!r}", file=sys.stderr)
        return 2
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        existing = inbox["claims"].get(args.slug)
        if existing and not args.force:
            print(f"ERROR: claim conflict: '{args.slug}' already claimed ({existing.get('area')}, {existing.get('branch')})", file=sys.stderr)
            return 1
        inbox["claims"][args.slug] = {
            "slug": args.slug,
            "area": args.area.strip(),
            "branch": (args.branch or "").strip(),
            "claimed_at": _now_iso(),
        }
        _atomic_write_json(inbox_path, inbox)
    print(f"Claimed '{args.slug}' (area={args.area.strip()})")
    return 0


def cmd_release(args: argparse.Namespace, inbox_path: Path) -> int:
    with _lock(inbox_path):
        inbox = _load_inbox(inbox_path)
        if args.slug not in inbox["claims"]:
            print(f"(claim '{args.slug}' not active)")
            return 0
        inbox["claims"].pop(args.slug, None)
        _atomic_write_json(inbox_path, inbox)
    print(f"Released claim '{args.slug}'")
    return 0


def cmd_claims(args: argparse.Namespace, inbox_path: Path) -> int:
    inbox = _load_inbox(inbox_path)
    claims = list(inbox["claims"].values())
    if args.json:
        print(json.dumps(claims, indent=2, ensure_ascii=False))
        return 0
    if not claims:
        print("(no active claims)")
        return 0
    for c in sorted(claims, key=lambda x: x.get("slug", "")):
        print(f"{c['slug']} | area={c.get('area', '')} | branch={c.get('branch', '')} | since={c.get('claimed_at', '')}")
    return 0


def _fmt_answer(qid: str, rec: dict[str, Any]) -> str:
    flag = " [UNAPPLIED]" if rec.get("unapplied") else ""
    prio = f" [{str(rec.get('priority', 'core')).upper()}]"
    parts = [f"{qid}{flag}{prio}"]
    if rec.get("title"):
        parts.append(str(rec["title"]))
    if rec.get("choice"):
        parts.append(f"choice={rec['choice']!r}")
    if rec.get("note"):
        parts.append(f"note={rec['note']!r}")
    return " | ".join(parts)


def cmd_open(args: argparse.Namespace, inbox_path: Path) -> int:
    inbox = _load_inbox(inbox_path)
    rows = [
        (qid, q)
        for qid, q in sorted(inbox["questions"].items())
        if isinstance(q, dict) and (args.all or q.get("status") == "open")
    ]
    if args.json:
        print(json.dumps([q for _, q in rows], indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print("(no open questions)")
        return 0
    for qid, q in rows:
        print(f"{qid} [{q.get('status')}] [{str(q.get('priority', 'core')).upper()}] {q.get('title')}")
    return 0


def cmd_query(args: argparse.Namespace, inbox_path: Path, settled_path: Path) -> int:
    settled = _load_settled(settled_path)
    answers = settled.get("answers") or {}
    if args.cmd == "unapplied":
        rows = [(k, v) for k, v in sorted(answers.items()) if isinstance(v, dict) and v.get("unapplied")]
        if args.json:
            print(json.dumps([{"qid": k, **v} for k, v in rows], indent=2, ensure_ascii=False))
        elif not rows:
            print("(no unapplied answers)")
        else:
            for k, v in rows:
                print(_fmt_answer(k, v))
        return 0

    if args.cmd == "applied":
        qid = _norm_qid(args.qid)
        with _lock(inbox_path):
            settled = _load_settled(settled_path)
            rec = settled["answers"].get(qid)
            if not rec:
                print(f"ERROR: settled answer not found: {qid}", file=sys.stderr)
                return 1
            rec["unapplied"] = False
            rec["applied_at"] = _now_iso()
            _atomic_write_json(settled_path, settled)
        print(f"Marked {qid} applied")
        return 0

    if args.cmd == "show":
        qid = _norm_qid(args.qid)
        inbox = _load_inbox(inbox_path)
        item = {"qid": qid, "question": inbox["questions"].get(qid), "answer": answers.get(qid)}
        if not item["question"] and not item["answer"]:
            print(f"ERROR: {qid} not found", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(item, indent=2, ensure_ascii=False))
        else:
            if item["question"]:
                q = item["question"]
                print(f"{qid} [{q.get('status')}] {q.get('title')}\n  {q.get('context')}")
                for i, o in enumerate(q.get("options") or []):
                    print(f"  {chr(ord('A') + i)}) {o}")
            if item["answer"]:
                print("Answer:", _fmt_answer(qid, item["answer"]))
        return 0

    # search
    terms = [t.lower() for t in args.terms if t.strip()]
    hits = []
    for k, v in sorted(answers.items()):
        if not isinstance(v, dict):
            continue
        hay = " ".join([k, str(v.get("title") or ""), str(v.get("choice") or ""), str(v.get("note") or "")]).lower()
        if all(t in hay for t in terms):
            hits.append((k, v))
    hits = hits[: max(1, args.limit)]
    if args.json:
        print(json.dumps([{"qid": k, **v} for k, v in hits], indent=2, ensure_ascii=False))
    elif not hits:
        print("(no matching answers)")
    else:
        for k, v in hits:
            print(_fmt_answer(k, v))
    return 0


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state-dir", default=argparse.SUPPRESS, help="Override runtime state dir (.harness-state)")
    common.add_argument("--settled-file", default=argparse.SUPPRESS, help="Override settled decisions JSON path")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Machine-readable JSON output")

    ap = argparse.ArgumentParser(description="Central Question & Decision Box (Email & Teams)", parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ask = sub.add_parser("ask", parents=[common], help="Post a new plain-language question (or revise in place)")
    p_ask.add_argument("--title", required=True)
    p_ask.add_argument("--context", required=True)
    p_ask.add_argument("--option", action="append", required=True)
    p_ask.add_argument("--priority", choices=("core", "detail"), default="core")
    p_ask.add_argument("--artifact", action="append", default=[])
    p_ask.add_argument("--id", help="Existing QID to revise in place")
    p_ask.add_argument("--replaces", help="Exact current title of --id (safety lock)")

    p_wd = sub.add_parser("withdraw", parents=[common], help="Soft-withdraw a question with reason (reversible)")
    p_wd.add_argument("qid")
    p_wd.add_argument("--reason", required=True)

    p_re = sub.add_parser("reopen", parents=[common], help="Reopen a withdrawn/answered question")
    p_re.add_argument("qid")

    p_dig = sub.add_parser("digest", parents=[common], help="Export open questions for Email or Microsoft Teams")
    p_dig.add_argument("--format", choices=("teams", "email", "md"), default="teams")
    p_dig.add_argument("--unsent", action="store_true", help="Only export questions not yet marked sent")
    p_dig.add_argument("--mark-sent", action="store_true", help="Record digest_sent_at timestamp on exported questions")
    p_dig.add_argument("--out", help="Write digest to file instead of stdout")

    p_ans = sub.add_parser("answer", parents=[common], help="Record or amend an owner answer directly")
    p_ans.add_argument("qid")
    p_ans.add_argument("choice")
    p_ans.add_argument("--note", default="")
    p_ans.add_argument("--amend", action="store_true")

    p_ing = sub.add_parser("ingest", parents=[common], help="Ingest Email or Teams reply text")
    p_ing.add_argument("file", nargs="?", default="-", help="Reply text file or '-' for stdin")
    p_ing.add_argument("--dry-run", action="store_true")

    p_blk = sub.add_parser("block", parents=[common], help="Park a blocked task with resume metadata")
    p_blk.add_argument("--task", required=True)
    p_blk.add_argument("--qid", action="append", required=True)
    p_blk.add_argument("--summary", required=True)
    p_blk.add_argument("--worktree")
    p_blk.add_argument("--branch")
    p_blk.add_argument("--claim")
    p_blk.add_argument("--provider", choices=("claude", "codex", "omp"))
    p_blk.add_argument("--session-id")
    p_blk.add_argument("--resume-cmd")
    p_blk.add_argument("--park", action="store_true", help="Commit safe WIP, push branch, release slot")

    sub.add_parser("ready", parents=[common], help="List unblocked tasks with 1-line resume commands")
    p_ack = sub.add_parser("ack", parents=[common], help="Acknowledge a resumed/completed blocked task")
    p_ack.add_argument("task")

    p_cl = sub.add_parser("claim", parents=[common], help="Claim an active slice to prevent duplicate work")
    p_cl.add_argument("slug")
    p_cl.add_argument("--area", required=True)
    p_cl.add_argument("--branch", default="")
    p_cl.add_argument("--force", action="store_true")

    p_rel = sub.add_parser("release", parents=[common], help="Release an active slice claim")
    p_rel.add_argument("slug")
    sub.add_parser("claims", parents=[common], help="List active slice claims")

    p_open = sub.add_parser("open", parents=[common], help="List open questions")
    p_open.add_argument("--all", action="store_true", help="Include answered and withdrawn questions")

    sub.add_parser("unapplied", parents=[common], help="List settled answers not yet applied in code")
    p_app = sub.add_parser("applied", parents=[common], help="Mark a settled answer applied")
    p_app.add_argument("qid")
    p_show = sub.add_parser("show", parents=[common], help="Show question + answer for one QID")
    p_show.add_argument("qid")
    p_srch = sub.add_parser("search", parents=[common], help="Keyword search across settled answers")
    p_srch.add_argument("terms", nargs="+")
    p_srch.add_argument("--limit", type=int, default=20)

    args = ap.parse_args(argv)
    if not hasattr(args, "state_dir"):
        args.state_dir = None
    if not hasattr(args, "settled_file"):
        args.settled_file = None
    if not hasattr(args, "json"):
        args.json = False
    root, inbox_path, settled_path = _paths(args.state_dir, args.settled_file)

    if args.cmd == "ask":
        return cmd_ask(args, inbox_path, settled_path)
    if args.cmd == "withdraw":
        return cmd_withdraw(args, inbox_path)
    if args.cmd == "reopen":
        return cmd_reopen(args, inbox_path)
    if args.cmd == "digest":
        return cmd_digest(args, inbox_path)
    if args.cmd == "answer":
        return cmd_answer(args, inbox_path, settled_path)
    if args.cmd == "ingest":
        return cmd_ingest(args, inbox_path, settled_path)
    if args.cmd == "block":
        return cmd_block(args, root, inbox_path, settled_path)
    if args.cmd == "ready":
        return cmd_ready(args, inbox_path, settled_path)
    if args.cmd == "ack":
        return cmd_ack(args, inbox_path)
    if args.cmd == "claim":
        return cmd_claim(args, inbox_path)
    if args.cmd == "release":
        return cmd_release(args, inbox_path)
    if args.cmd == "claims":
        return cmd_claims(args, inbox_path)
    if args.cmd == "open":
        return cmd_open(args, inbox_path)
    return cmd_query(args, inbox_path, settled_path)


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Emit a lean, prompt-cache-friendly session status summary (<700 B).

Runs on SessionStart (--print) and SessionEnd (--sweep) across Claude Code,
Codex (--codex), and OMP. Avoids per-second timestamps so KV prompt prefix
caches stay warm.

Usage: render-status.py [--print] [--codex] [--sweep]
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

STALE_BEHIND_THRESHOLD = 100


def _read_stdin_cwd() -> str | None:
    if sys.stdin.isatty():
        return None
    try:
        data = json.load(sys.stdin)
    except Exception:
        return None
    if isinstance(data, dict):
        c = data.get("cwd")
        if isinstance(c, str) and os.path.isdir(c):
            return c
    return None


def _qbox_summary(main_root: pathlib.Path, root: pathlib.Path) -> tuple[int, int, int, list[str]]:
    state_dir = pathlib.Path(os.environ.get("QBOX_DIR") or (main_root / ".harness-state"))
    inbox_path = state_dir / "inbox.json"
    settled_path = root / "docs" / "decisions-settled.json"

    open_n = ready_n = 0
    if inbox_path.is_file():
        try:
            inbox = json.loads(inbox_path.read_text(encoding="utf-8"))
            qs = inbox.get("questions") or {}
            open_n = sum(1 for q in qs.values() if isinstance(q, dict) and q.get("status") == "open")
            blocked = inbox.get("blocked") or {}
            ready_n = sum(1 for b in blocked.values() if isinstance(b, dict) and b.get("status") == "ready")
        except Exception:
            pass

    unapplied: list[str] = []
    if settled_path.is_file():
        try:
            doc = json.loads(settled_path.read_text(encoding="utf-8"))
            answers = doc.get("answers") or {}
            unapplied = sorted(
                qid for qid, entry in answers.items() if isinstance(entry, dict) and entry.get("unapplied")
            )
        except Exception:
            pass
    return open_n, ready_n, len(unapplied), unapplied[:8]


def _active_worktrees(main_root: pathlib.Path, git) -> list[str]:
    raw = git("worktree", "list", "--porcelain")
    active: list[str] = []
    cur_path = None
    cur_branch = None
    for line in raw.splitlines() + [""]:
        if line.startswith("worktree "):
            cur_path = pathlib.Path(line[len("worktree ") :].strip()).resolve()
            cur_branch = None
        elif line.startswith("branch "):
            cur_branch = line[len("branch ") :].strip().removeprefix("refs/heads/")
        elif line == "" and cur_path is not None:
            if cur_path != main_root:
                label = f"{cur_path.name} ({cur_branch})" if cur_branch else cur_path.name
                active.append(label)
            cur_path = None
            cur_branch = None
    return active


def _backlog_counts(root: pathlib.Path) -> tuple[int, int]:
    bp = root / "docs" / "backlog.md"
    if not bp.is_file():
        return 0, 0
    p0 = p1 = 0
    for line in bp.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("- "):
            continue
        head = line[:120]
        if re.search(r"(?:·|\s)P0(?:\s|·|$)", head):
            p0 += 1
        elif re.search(r"(?:·|\s)P1(?:\s|·|$)", head):
            p1 += 1
    return p0, p1


def main() -> int:
    codex = "--codex" in sys.argv
    do_print = "--print" in sys.argv
    do_sweep = "--sweep" in sys.argv
    work_cwd = _read_stdin_cwd() if codex else None

    def git(*a: str) -> str:
        cmd = ["git", *(["-C", work_cwd] if work_cwd else []), *a]
        try:
            return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            return ""

    root = pathlib.Path(git("rev-parse", "--show-toplevel") or work_cwd or ".").resolve()
    common = pathlib.Path(git("rev-parse", "--path-format=absolute", "--git-common-dir") or (root / ".git")).resolve()
    main_root = common.parent

    head = git("log", "-1", "--format=%h %cd %s", "--date=short", "HEAD")[:100] or "(no commits yet)"
    active_wt = _active_worktrees(main_root, git)
    open_n, ready_n, unapplied_n, unapplied_sample = _qbox_summary(main_root, root)
    p0, p1 = _backlog_counts(root)

    shown_wt = active_wt[:6]
    wt_summary = ", ".join(shown_wt) + (f" (+{len(active_wt) - len(shown_wt)} more)" if len(active_wt) > len(shown_wt) else "")
    lines = [
        "# Workspace Status (live)",
        f"HEAD: {head}",
        f"Active worktrees ({len(active_wt)}): {wt_summary if active_wt else 'none'}",
        f"Question Box: {open_n} open · {ready_n} ready-to-resume · {unapplied_n} unapplied"
        + (f" ({', '.join(unapplied_sample)}{' ...' if unapplied_n > len(unapplied_sample) else ''})" if unapplied_sample else ""),
        f"Open backlog (docs/backlog.md): {p0} P0 · {p1} P1",
    ]

    behind_raw = git("rev-list", "--count", "HEAD..origin/main")
    if behind_raw.isdigit() and int(behind_raw) > STALE_BEHIND_THRESHOLD:
        cur_branch = git("branch", "--show-current") or "detached"
        lines.append(f"WARNING: branch {cur_branch} is {behind_raw} commits behind origin/main — rebase soon")

    text = "\n".join(lines) + "\n"

    if do_sweep:
        # Prune stale git worktree administrative metadata cleanly on session end.
        try:
            subprocess.run(
                ["git", "-C", str(main_root), "worktree", "prune"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception:
            pass

    if codex:
        if do_print:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "SessionStart",
                            "additionalContext": text,
                        }
                    }
                )
            )
        else:
            print("{}")
    elif do_print:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        if "--codex" in sys.argv:
            print("{}")
        raise SystemExit(0)

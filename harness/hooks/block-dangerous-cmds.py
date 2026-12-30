#!/usr/bin/env python3
"""Fail-closed PreToolUse Bash safety hook for Claude Code, Codex, and OMP.

Blocks:
- Recursive rm (-r/-R/--recursive) outside safe scratch paths (a specific child
  under `.worktrees/<name>/`, `/tmp/`, `/private/tmp/`, or `$TMPDIR`).
- Destructive git ops: `git reset --hard`, `git clean -f`, `git checkout|restore .`,
  `git push --force / -f / +ref` (allows `--force-with-lease` on non-main branches),
  `git push --delete main` / `:main`, `git --no-verify`, `git commit -n`, and
  `core.hooksPath` overrides.
- Shell polling loops (`while`/`until` + `sleep`, incl. `sleep 0.x`) and blocking
  sleeps >= 30s.

Inspects compound commands (`&&`, `||`, `;`, `|`), `sh -c`/`bash -c` nested bodies,
and `$(...)` substitutions. Fails CLOSED on malformed stdin or unresolvable rm targets.
Pure Python 3 stdlib, zero subprocesses.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys


def _has_glob(seg: str) -> bool:
    return any(c in seg for c in "*?[") or any(op in seg for op in ("!(", "@(", "+("))


_WORKTREE_SCRATCH_DIRS = frozenset({
    "target", "build", "dist", "tmp", ".tmp", "out",
    "node_modules", ".pytest_cache", "__pycache__", ".mypy_cache", ".ruff_cache",
})


def _allowed_rm_target(target: str, cwd: str | None) -> bool:
    t = target.strip("'\"")
    tmp = os.environ.get("TMPDIR", "")
    if tmp:
        t = t.replace("${TMPDIR}", tmp).replace("$TMPDIR", tmp)
    if not t or "$" in t or t.startswith("~") or ("{" in t and "}" in t):
        return False
    saw_glob = False
    for seg in t.split("/"):
        if seg.startswith(".") and _has_glob(seg):
            return False
        if seg == ".." and saw_glob:
            return False
        if _has_glob(seg):
            saw_glob = True
    if not os.path.isabs(t) and cwd is None:
        return False
    p = os.path.normpath(t if os.path.isabs(t) else os.path.join(cwd or "", t))
    parts = p.split(os.sep)
    if ".worktrees" in parts:
        idx = parts.index(".worktrees")
        if (
            idx < len(parts) - 1
            and parts[idx + 1] not in ("", ".", "..")
            and not any(_has_glob(seg) for seg in parts[: idx + 2])
        ):
            # Allow removing a specific worktree dir itself from outside it, or a
            # known build/cache scratch subdir inside `.worktrees/<name>/` — never `src/`.
            if idx == len(parts) - 2:
                norm_cwd = os.path.normpath(cwd) if cwd else ""
                if norm_cwd and not (norm_cwd == p or norm_cwd.startswith(p + os.sep)):
                    return True
            elif parts[idx + 2] in _WORKTREE_SCRATCH_DIRS or parts[idx + 2].startswith("target-"):
                return True
    # Never treat paths inside the project root (outside .worktrees/<name>/) as /tmp scratch
    # even when the repo itself is checked out under /tmp (e.g. CI or temp test clones).
    proj = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if proj:
        norm_proj = os.path.normpath(proj)
        if p == norm_proj or p.startswith(norm_proj + os.sep):
            return False
    roots = ["/tmp", "/private/tmp"] + ([os.path.normpath(tmp)] if tmp else [])
    for r in roots:
        if p != r and p.startswith(r + os.sep):
            first = p[len(r) + 1 :].split(os.sep, 1)[0]
            if first and first not in (".", "..") and not _has_glob(first):
                return True
    return False


_SUBSHELL_RE = re.compile(r"\$\(([^()]+)\)|`([^`]+)`")
_POLL_LOOP_RE = re.compile(
    r"(?:^|[;&|\n'\"])\s*(?:while|until)\b[\s\S]{0,400}\bsleep\s+[0-9]",
    re.IGNORECASE,
)


def _split_shell_segments(cmd: str) -> list[str]:
    """Split on shell command separators (&&, ||, ;, |, newline) OUTSIDE quotes."""
    segs: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in (";", "\n"):
                segs.append("".join(buf))
                buf = []
                i += 1
                continue
            if ch in ("&", "|"):
                if i + 1 < n and cmd[i + 1] == ch:
                    segs.append("".join(buf))
                    buf = []
                    i += 2
                    continue
                if ch == "|":
                    segs.append("".join(buf))
                    buf = []
                    i += 1
                    continue
        buf.append(ch)
        i += 1
    if buf:
        segs.append("".join(buf))
    return segs


def _strip_quoted_heredocs(cmd: str) -> str:
    """Strip single-quoted heredoc bodies (`<<'EOF' ... EOF`) so code/docs inside
    a quoted heredoc do not trigger false positives on prose or Python snippets."""
    lines = cmd.splitlines()
    out: list[str] = []
    delim: str | None = None
    for line in lines:
        if delim is not None:
            if line.strip() == delim:
                delim = None
            continue
        m = re.search(r"<<-?\s*'([A-Za-z0-9_]+)'", line)
        out.append(line)
        if m:
            delim = m.group(1)
    return "\n".join(out)


def _parse_sleep_secs(tok: str) -> float | None:
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)([smhd])?$", tok.strip())
    if not m:
        return None
    val = float(m.group(1))
    mult = {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}.get(m.group(2) or "s", 1.0)
    return val * mult


def _check_segment(seg: str, cwd: str | None) -> tuple[str | None, str | None]:
    seg = seg.strip()
    if not seg or seg.startswith("#"):
        return None, cwd
    try:
        tokens = shlex.split(seg, posix=True)
    except ValueError:
        tokens = seg.split()
    if not tokens:
        return None, cwd

    # Drop leading env assignments (FOO=bar cmd ...) and wrappers (env, timeout, command, sudo)
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if "=" in tok and not tok.startswith("-") and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            idx += 1
            continue
        if tok in ("env", "command", "sudo", "nohup"):
            idx += 1
            continue
        if tok == "timeout":
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                idx += 2 if tokens[idx] in ("-k", "-s", "--signal", "--kill-after") else 1
            if idx < len(tokens):
                idx += 1  # duration
            continue
        break
    if idx >= len(tokens):
        return None, cwd

    cmd = os.path.basename(tokens[idx])
    args = tokens[idx + 1 :]

    # Track cwd across `cd <dir>`
    if cmd == "cd":
        target = next((a for a in args if not a.startswith("-")), "")
        if not target or "$" in target or target.startswith("~"):
            return None, None
        new_cwd = os.path.normpath(target if os.path.isabs(target) else os.path.join(cwd or "", target))
        return None, new_cwd

    # Inspect nested `sh -c '...'` / `bash -c '...'` / `zsh -c '...'`
    if cmd in ("sh", "bash", "zsh", "dash") and "-c" in args:
        c_idx = args.index("-c")
        if c_idx + 1 < len(args):
            body = args[c_idx + 1]
            if body == "--" and c_idx + 2 < len(args):
                body = args[c_idx + 2]
            err = check_command(body, cwd)
            if err:
                return err, cwd

    # Blocking sleep >= 30s
    if cmd == "sleep" and args:
        secs = _parse_sleep_secs(args[0])
        if secs is not None and secs >= 30.0:
            return f"blocking sleep {args[0]} (>= 30s) — use async tools instead of sleeping", cwd

    # Recursive rm guard
    if cmd == "rm":
        recursive = False
        targets: list[str] = []
        end_opts = False
        for a in args:
            if a == "--" and not end_opts:
                end_opts = True
                continue
            if not end_opts and a.startswith("-"):
                if a == "--recursive" or (not a.startswith("--") and ("r" in a[1:] or "R" in a[1:])):
                    recursive = True
                continue
            targets.append(a)
        if recursive:
            if not targets:
                return "recursive rm with no explicit target", cwd
            for t in targets:
                if not _allowed_rm_target(t, cwd):
                    return f"recursive rm target '{t}' is outside safe scratch (.worktrees/<name>/ or /tmp/)", cwd

    # Git safety checks
    if cmd == "git":
        joined = " ".join(args)
        if "core.hookspath" in joined.lower():
            return "modifying or bypassing core.hooksPath is forbidden", cwd
        # Extract subcommand skipping global git options (`-C dir`, `-c k=v`, etc.)
        g = 0
        while g < len(args) and args[g].startswith("-"):
            opt = args[g]
            g += 2 if opt in ("-C", "-c", "--git-dir", "--work-tree") else 1
        sub = args[g] if g < len(args) else ""
        sub_args = args[g + 1 :] if g < len(args) else []

        if "--no-verify" in sub_args:
            return f"git {sub} --no-verify bypasses required git hooks", cwd
        if sub == "commit" and any(
            a == "-n" or (a.startswith("-") and not a.startswith("--") and "n" in a[1:]) for a in sub_args
        ):
            return "git commit -n bypasses required pre-commit hooks", cwd
        if sub == "reset" and "--hard" in sub_args:
            return "git reset --hard destroys uncommitted work", cwd
        if sub == "clean" and any(
            a in ("-f", "--force") or (a.startswith("-") and not a.startswith("--") and "f" in a[1:])
            for a in sub_args
        ):
            return "git clean -f permanently deletes untracked files", cwd
        if sub in ("checkout", "restore") and any(a in (".", "./", "--", ":/") for a in sub_args):
            if "." in sub_args or "./" in sub_args or ":/" in sub_args:
                return f"git {sub} . discards all local changes", cwd
        if sub == "push":
            if any(a in ("-f", "--force") for a in sub_args):
                return "git push --force rewrites remote history (use --force-with-lease on feature branches only)", cwd
            if any(a.startswith("+") and len(a) > 1 for a in sub_args):
                return "git push +refspec force-pushes remote history", cwd
            if "--delete" in sub_args and any(a in ("main", "master") for a in sub_args):
                return "deleting main/master branch is forbidden", cwd
            if any(a in (":main", ":master") for a in sub_args):
                return "deleting main/master branch is forbidden", cwd

    return None, cwd


def check_command(command: str, cwd: str | None) -> str | None:
    stripped = _strip_quoted_heredocs(command)
    if _POLL_LOOP_RE.search(stripped):
        return "shell polling loop (while/until + sleep) is forbidden — wait reactively or check once"

    # Check command substitutions first
    for m in _SUBSHELL_RE.finditer(stripped):
        inner = m.group(1) or m.group(2) or ""
        err = check_command(inner, cwd)
        if err:
            return err

    cur_cwd = cwd
    for seg in _split_shell_segments(stripped):
        err, cur_cwd = _check_segment(seg, cur_cwd)
        if err:
            return err
    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception as exc:
        print(f"ERROR: dangerous: malformed hook payload (fail-closed): {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("ERROR: dangerous: invalid hook payload (fail-closed)", file=sys.stderr)
        return 2

    ti = data.get("tool_input")
    if isinstance(ti, dict):
        cmd = str(ti.get("command") or "")
    elif isinstance(ti, str):
        cmd = ti
    else:
        cmd = ""

    cwd = str(data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    why = check_command(cmd, cwd)
    if why:
        print(f"ERROR: dangerous: {why}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

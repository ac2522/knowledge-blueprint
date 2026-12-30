#!/usr/bin/env python3
"""Just-in-time, non-blocking context reminder hook for Claude Code, Codex, and OMP.

Reads `jit_domains` from `harness/config.json`. Fires at most once per domain
per session, and stays silent if the agent has already read any canonical doc
listed in `silenced_by_docs` for that domain.

Protocol (PostToolUse on Read|Write|Edit|MultiEdit|apply_patch):
Emits `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ...}}`.
Always fails OPEN (never blocks a tool call).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import pathlib
import sys
import tempfile

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None  # type: ignore[assignment]

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from _patch_common import extract_patch_paths, strip_worktree_prefix  # noqa: E402

SCRIPT_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_domains(roots: list[str]) -> list[dict]:
    for r in (*roots, SCRIPT_REPO_ROOT):
        if not r:
            continue
        cfg = pathlib.Path(r) / "harness" / "config.json"
        if cfg.is_file():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8"))
                doms = data.get("jit_domains") or []
                if isinstance(doms, list):
                    return [d for d in doms if isinstance(d, dict) and d.get("id") and d.get("reminder")]
            except Exception:
                return []
    return []


def _expand_repo_roots(roots: list[str], cwd: str) -> list[str]:
    raw: set[str] = set()

    def _add(p: str) -> None:
        if not p:
            return
        norm = os.path.normpath(p).replace("\\", "/")
        raw.add(norm)
        if os.path.exists(norm):
            raw.add(os.path.realpath(norm).replace("\\", "/"))

    for r in [SCRIPT_REPO_ROOT, *roots, cwd]:
        if not r:
            continue
        norm = os.path.normpath(r).replace("\\", "/")
        _add(norm)
        parts = norm.split("/")
        for idx in range(len(parts) - 1):
            if parts[idx] == ".worktrees" and idx > 0:
                _add("/".join(parts[:idx]))
            elif parts[idx] == ".claude" and idx + 1 < len(parts) and parts[idx + 1] == "worktrees" and idx > 0:
                _add("/".join(parts[:idx]))

    ordered = sorted(raw, key=len)
    canonical: list[str] = []
    for r in ordered:
        if not any(r.startswith(parent + "/") for parent in canonical):
            canonical.append(r)
    return sorted(canonical, key=len, reverse=True)


def _normalize_rel(path: str, cwd: str, roots: list[str]) -> str:
    if not path:
        return ""
    p = path.replace("\\", "/")
    if not os.path.isabs(p):
        base = (cwd or os.environ.get("CLAUDE_PROJECT_DIR") or SCRIPT_REPO_ROOT).replace("\\", "/")
        p = os.path.normpath(os.path.join(base, p)).replace("\\", "/")

    norm_p = os.path.normpath(p).replace("\\", "/")
    cands = [norm_p]
    if os.path.exists(norm_p) or os.path.islink(norm_p):
        rp = os.path.realpath(norm_p).replace("\\", "/")
        if rp != norm_p:
            cands.append(rp)

    for cand in cands:
        for r in _expand_repo_roots(roots, cwd):
            if cand == r:
                return ""
            if cand.startswith(r + "/"):
                return strip_worktree_prefix(cand[len(r) + 1 :])
    return ""


def _state_path(session_key: str) -> pathlib.Path:
    digest = hashlib.sha256(session_key.encode("utf-8")).hexdigest()[:24]
    uid = getattr(os, "getuid", lambda: 0)()
    base = pathlib.Path(tempfile.gettempdir()) / f"agent-harness-jit-{uid}"
    return base / f"{digest}.json"


@contextlib.contextmanager
def _locked_state(path: pathlib.Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    lock_path = path.parent / f".{path.name}.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _load_state(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {"read": list(data.get("read") or []), "sent": list(data.get("sent") or [])}
    except Exception:
        pass
    return {"read": [], "sent": []}


def _save_state(path: pathlib.Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".jit-state.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0

    sid = str(data.get("session_id") or data.get("transcript_path") or "default")
    cwd = str(data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "")
    roots = [os.environ.get("CLAUDE_PROJECT_DIR") or "", cwd]
    domains = _load_domains(roots)
    if not domains:
        return 0

    ti = data.get("tool_input")
    paths: list[str] = []
    if isinstance(ti, str):
        paths.extend(extract_patch_paths(ti))
    elif isinstance(ti, dict):
        fp = str(ti.get("file_path") or ti.get("path") or "")
        if fp:
            paths.append(fp)
        patch_text = str(ti.get("input") or ti.get("patch") or ti.get("diff") or "")
        if patch_text and not paths:
            paths.extend(extract_patch_paths(patch_text))

    if not paths:
        return 0

    spath = _state_path(sid)
    msgs: list[str] = []
    with _locked_state(spath):
        st = _load_state(spath)
        changed = False
        for fp in paths:
            rel = _normalize_rel(fp, cwd, roots)
            if not rel:
                continue
            for dom in domains:
                dom_id = str(dom["id"])
                silencers = [str(x).strip("/") for x in (dom.get("silenced_by_docs") or [])]
                if rel in silencers:
                    if dom_id not in st["read"]:
                        st["read"].append(dom_id)
                        changed = True
                    continue
                prefixes = [str(x).lstrip("/") for x in (dom.get("prefixes") or [])]
                if any(rel.startswith(p) for p in prefixes):
                    if dom_id not in st["read"] and dom_id not in st["sent"]:
                        st["sent"].append(dom_id)
                        changed = True
                        msgs.append(str(dom["reminder"]).format(rel=rel))
        if changed:
            _save_state(spath, st)

    if msgs:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": "\n".join(msgs),
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)

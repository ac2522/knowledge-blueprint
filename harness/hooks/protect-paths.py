#!/usr/bin/env python3
"""Fail-closed PreToolUse + Git hook guarding owner-protected paths from harness/config.json.

Protocols:
- Stdin JSON from Claude Code / Codex (Write|Edit|MultiEdit|apply_patch) or
  OMP (.omp/extensions/harness-hooks.ts -> Write|Edit|MultiEdit|apply_patch|ast_edit).
- CLI mode: protect-paths.py --staged | --files <path>...
Fails CLOSED on malformed hook stdin or unidentifiable edit targets.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from _patch_common import (  # noqa: E402
    expand_ast_edit_specs,
    extract_patch_paths,
    normalize_uri_path,
    resolve_existing_symlinks,
    scope_overlaps_dir,
    scope_spec_overlaps_dir,
    strip_worktree_prefix,
)

SCRIPT_REPO_ROOT = str(Path(_HERE).resolve().parent.parent)


def _load_config(roots: list[str]) -> tuple[tuple[str, ...], str]:
    candidates: list[Path] = []
    for r in (*roots, SCRIPT_REPO_ROOT):
        if r:
            p = Path(r) / "harness" / "config.json"
            if p not in candidates:
                candidates.append(p)
    for cfg_path in candidates:
        if cfg_path.is_file():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            raw_paths = data.get("protected_paths") or []
            if not isinstance(raw_paths, list):
                raise ValueError("protected_paths must be a list")
            protected = tuple(str(x).strip().strip("/") for x in raw_paths if str(x).strip())
            override_env = str(data.get("protected_override_env") or "OWNER_PROTECTED_OK").strip()
            return protected, override_env
    return (), "OWNER_PROTECTED_OK"


def _deepest_existing_dir(path: str) -> str | None:
    cur = os.path.normpath(path)
    if os.path.isdir(cur):
        return cur
    cur = os.path.dirname(cur)
    while cur:
        if os.path.isdir(cur):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
    return None


def _discover_git_roots(dirs: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for d in dirs:
        if not d:
            continue
        existing = _deepest_existing_dir(d)
        if not existing or existing in seen:
            continue
        seen.add(existing)
        try:
            raw = subprocess.check_output(
                ["git", "-C", existing, "rev-parse", "--show-toplevel", "--path-format=absolute", "--git-common-dir"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            continue
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) >= 1:
            out.append(lines[0])
        if len(lines) >= 2:
            common = os.path.normpath(lines[1])
            if os.path.basename(common) == ".git":
                out.append(os.path.dirname(common))
    return out


def _candidate_rels(path: str, cwd: str, roots: list[str]) -> list[str]:
    if not path:
        return []
    p = path.replace("\\", "/")
    if not os.path.isabs(p):
        base = (cwd or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).replace("\\", "/")
        p = os.path.normpath(os.path.join(base, p)).replace("\\", "/")

    norm_p = os.path.normpath(p).replace("\\", "/")
    rp = resolve_existing_symlinks(p).replace("\\", "/")
    raw_cands = [norm_p] + ([rp] if rp != norm_p else [])

    all_roots = list(roots) + _discover_git_roots(list(roots) + raw_cands)
    norm_roots = sorted(
        {os.path.normpath(x).replace("\\", "/") for x in all_roots if x}
        | {os.path.realpath(x).replace("\\", "/") for x in all_roots if x and os.path.exists(x)},
        key=len,
        reverse=True,
    )
    rels: list[str] = []
    for cand in raw_cands:
        for r in norm_roots:
            if cand == r:
                break
            if cand.startswith(r + "/"):
                rel = strip_worktree_prefix(cand[len(r) + 1 :])
                if rel and rel not in rels:
                    rels.append(rel)
    return rels


def check_path(
    rel: str | None,
    protected_dirs: tuple[str, ...],
    override_env: str,
    *,
    allow_scope_match: bool = False,
) -> str | None:
    if not protected_dirs:
        return None
    if os.environ.get("OWNER_OVERRIDE_OK") == "1" or os.environ.get(override_env) == "1":
        return None
    if rel is None:
        return None
    norm = rel.strip("/")
    if not norm:
        if allow_scope_match:
            return f"broad edit scope '.' includes protected paths (requires {override_env}=1)"
        return None
    for pdir in protected_dirs:
        if norm == pdir or norm.startswith(pdir + "/"):
            return f"protected path '{norm}' (configured in harness/config.json; requires {override_env}=1)"
        if allow_scope_match and scope_overlaps_dir(norm, pdir):
            return f"edit scope '{norm}' overlaps protected path '{pdir}' (requires {override_env}=1)"
    return None


def _run_cli(argv: list[str]) -> int:
    cwd = os.getcwd()
    try:
        protected, override_env = _load_config([cwd])
    except Exception as exc:
        print(f"ERROR: protected-path: invalid harness/config.json (fail-closed): {exc}", file=sys.stderr)
        return 2
    if argv and argv[0] == "--staged":
        out = subprocess.check_output(
            ["git", "-c", "diff.relative=false", "diff", "--cached", "--name-only", "--no-renames", "-z", "--diff-filter=ACMRD"],
        )
        files = [f.decode("utf-8", errors="surrogateescape") for f in out.split(b"\x00") if f]
    elif argv and argv[0] == "--files":
        files = argv[1:]
    else:
        print("usage: protect-paths.py --staged | --files <path>...", file=sys.stderr)
        return 2

    errs: list[str] = []
    for f in files:
        cands = [strip_worktree_prefix(f)]
        if argv[0] == "--files":
            for rel in _candidate_rels(f, cwd, [cwd]):
                if rel not in cands:
                    cands.append(rel)
        for rel in cands:
            why = check_path(rel, protected, override_env)
            if why:
                errs.append(f"ERROR: protected-path: {why}")
                break
    if errs:
        print("\n".join(errs), file=sys.stderr)
        return 1
    return 0


def _run_hook() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception as exc:
        print(f"ERROR: protected-path: malformed hook payload (fail-closed): {exc}", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print("ERROR: protected-path: invalid hook payload (fail-closed)", file=sys.stderr)
        return 2

    cwd = str(data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    roots = [cwd, os.environ.get("CLAUDE_PROJECT_DIR") or "", os.getcwd()]
    try:
        protected, override_env = _load_config(roots)
    except Exception as exc:
        print(f"ERROR: protected-path: invalid harness/config.json (fail-closed): {exc}", file=sys.stderr)
        return 2

    tname = str(data.get("tool_name") or "")
    ti = data.get("tool_input")
    file_paths: list[str] = []
    is_scope_tool = False
    is_write_tool = False

    if tname == "apply_patch":
        is_write_tool = True
        if isinstance(ti, str):
            file_paths.extend(extract_patch_paths(ti))
        elif isinstance(ti, dict):
            for key in ("input", "patch", "diff", "command", "content"):
                if isinstance(ti.get(key), str) and ti[key]:
                    file_paths.extend(extract_patch_paths(ti[key]))
            for key in ("file_path", "path", "rename", "move", "dest", "destination"):
                if isinstance(ti.get(key), str) and ti[key].strip():
                    file_paths.append(ti[key].strip())
    elif tname == "ast_edit":
        is_write_tool = True
        is_scope_tool = True
        if isinstance(ti, dict):
            file_paths.extend(expand_ast_edit_specs(ti))
    elif tname in ("Write", "Edit", "MultiEdit", "write", "edit"):
        is_write_tool = True
        if isinstance(ti, dict):
            for key in ("file_path", "path", "rename", "move", "dest", "destination"):
                val = ti.get(key)
                if isinstance(val, str) and val.strip():
                    file_paths.append(val.strip())
            if isinstance(ti.get("paths"), list):
                file_paths.extend(str(p) for p in ti["paths"] if isinstance(p, str) and p.strip())
            if isinstance(ti.get("edits"), list):
                for ed in ti["edits"]:
                    if isinstance(ed, dict):
                        for rkey in ("rename", "move", "dest", "destination", "path", "file_path"):
                            if isinstance(ed.get(rkey), str) and ed[rkey].strip():
                                file_paths.append(ed[rkey].strip())
            for key in ("input", "patch", "diff"):
                if isinstance(ti.get(key), str) and ti[key]:
                    file_paths.extend(extract_patch_paths(ti[key]))
    else:
        return 0

    override = os.environ.get("OWNER_OVERRIDE_OK") == "1" or os.environ.get(override_env) == "1"
    why = None
    if not protected:
        return 0
    if is_write_tool and not file_paths:
        if not override:
            why = (
                f"ast_edit omitted target paths (whole-repo scope includes protected paths; requires {override_env}=1)"
                if is_scope_tool
                else "edit/patch payload has no identifiable target path (fail-closed)"
            )
    else:
        all_roots = list(roots) + _discover_git_roots(list(roots))
        for raw_path in file_paths:
            decoded, uri_err = normalize_uri_path(raw_path)
            if uri_err:
                if not override:
                    why = uri_err
                    break
                continue
            assert decoded is not None
            if is_scope_tool:
                for pdir in protected:
                    if not override and scope_spec_overlaps_dir(decoded, cwd, all_roots, pdir):
                        why = f"ast_edit scope '{decoded}' overlaps protected path '{pdir}' (requires {override_env}=1)"
                        break
                if why:
                    break
            cands = _candidate_rels(decoded, cwd, all_roots)
            if not cands and not os.path.isabs(decoded):
                cands = [strip_worktree_prefix(decoded)]
            for rel in cands:
                why = check_path(rel, protected, override_env, allow_scope_match=is_scope_tool)
                if why:
                    break
            if why:
                break

    if why:
        print(f"ERROR: protected-path: {why}", file=sys.stderr)
        return 2
    return 0


def main() -> int:
    if len(sys.argv) > 1:
        return _run_cli(sys.argv[1:])
    return _run_hook()


if __name__ == "__main__":
    raise SystemExit(main())

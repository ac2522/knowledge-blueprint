#!/usr/bin/env python3
"""Shared patch/diff/scope/URI/path helpers for hook scripts.

Single canonical parser and scope-overlap matcher used by protect-paths.py
and jit-context.py so Claude Code, Codex, and OMP share
identical path/scope rules and cannot drift:
- Codex / Claude apply_patch (`*** Begin Patch` .. `*** End Patch`, `*** Update|Add|Delete File:`, `*** Move to:`)
- OMP default hashline (`[path#TAG]`, `MV <dest>`, verbatim body)
- OMP sloppy (`*** Edit File: <path>[ all]`, verbatim body)
- OMP magic (`# <path>`, verbatim body; fallback only when no structured diff headers exist)
- Standard git / GNU unified diffs (`diff --git`, `rename/copy from|to`,
  hunk-aware `@@ -a,b +c,d @@` tracking incl. blank context lines, `---`/`+++`
  with quoted UTF-8/octal paths and tab- or space-separated timestamps)
- Glob/brace/caret/ancestor/worktree/symlink scope overlap & `file://` URI decoding
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
import re
import urllib.parse

GLOB_CHARS = frozenset("*?[{")

_APPLY_FILE_RE = re.compile(r"^\*\*\*\s+(Update|Add|Delete|Edit)\s+File:\s*(.+?)\s*$")
_APPLY_MOVE_RE = re.compile(r"^\*\*\*\s+Move\s+to:\s*(.+?)\s*$")
_HASHLINE_HDR_RE = re.compile(r"^\[([^\]#\n]+?)#[^\]\n]+\]\s*$")
_HASHLINE_MV_RE = re.compile(r"^MV\s+(.+?)\s*$")
_MAGIC_HDR_RE = re.compile(r"^#\s+([^\s#][^\n]*?)\s*$")
_DIFF_GIT_RE = re.compile(r'^diff --git\s+("(?:[^"\\]|\\.)*"|\S+)\s+("(?:[^"\\]|\\.)*"|\S+)\s*$')
_RENAME_RE = re.compile(r"^(?:rename|copy)\s+(from|to)\s+(.+?)\s*$")
_UNIFIED_HDR_RE = re.compile(r"^(\+\+\+|---)\s+(.+?)\s*$")
_HUNK_HDR_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
_SPACE_TS_RE = re.compile(r"\s+\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\s*[+-]\d{4}|Z)?)?.*$")
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://")


def strip_worktree_prefix(rel: str) -> str:
    """Normalize a repo-relative path and strip a leading `.worktrees/<slot>/`
    or `.claude/worktrees/<slot>/` prefix when a child path follows."""
    rel = posixpath.normpath(rel.replace("\\", "/"))
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    if rel == ".":
        return ""
    parts = rel.split("/")
    if len(parts) > 2 and parts[0] == ".worktrees" and parts[1] not in ("", ".", ".."):
        return "/".join(parts[2:])
    if len(parts) > 3 and parts[0] == ".claude" and parts[1] == "worktrees" and parts[2] not in ("", ".", ".."):
        return "/".join(parts[3:])
    return rel


def resolve_existing_symlinks(path: str) -> str:
    """Resolve symlinks on `path` (or its deepest existing ancestor) so a
    symlink pointing into a protected path, repo root, or ancestor cannot
    bypass path/scope matching."""
    norm = os.path.normpath(path)
    if os.path.exists(norm) or os.path.islink(norm):
        return os.path.realpath(norm)
    cur = norm
    tail: list[str] = []
    while True:
        parent, base = os.path.split(cur)
        if not base or parent == cur:
            return norm
        tail.append(base)
        cur = parent
        if os.path.exists(cur) or os.path.islink(cur):
            return os.path.normpath(os.path.join(os.path.realpath(cur), *reversed(tail)))


def normalize_uri_path(raw: str) -> tuple[str | None, str | None]:
    """Decode `file://` URIs (including `file://localhost/...` and `%XX` escapes)
    and reject remote/non-file URIs fail-closed. Plain paths pass through."""
    m = _SCHEME_RE.match(raw)
    if not m:
        return raw, None
    scheme = m.group(1).lower()
    if scheme != "file":
        return None, f"unverifiable URI scope '{raw}' (fail-closed)"
    parsed = urllib.parse.urlparse(raw)
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        return None, f"remote file URI '{raw}' is unverifiable (fail-closed)"
    decoded = urllib.parse.unquote(parsed.path or "")
    if not decoded:
        return None, f"empty file URI '{raw}' (fail-closed)"
    return decoded, None


def _expand_braces(pattern: str, limit: int = 32) -> list[str] | None:
    """Expand `{a,b}` brace groups (including slash-containing groups like
    `{src/api,config/production}/**/*.py`). Returns None if malformed or
    expansion exceeds `limit` so callers fail conservatively (overlap=True)."""
    start = pattern.find("{")
    if start == -1:
        return [pattern]
    depth = 0
    parts: list[str] = []
    cur: list[str] = []
    end = -1
    for idx in range(start + 1, len(pattern)):
        ch = pattern[idx]
        if ch == "{":
            depth += 1
            cur.append(ch)
        elif ch == "}":
            if depth == 0:
                parts.append("".join(cur))
                end = idx
                break
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if end == -1:
        return None
    prefix = pattern[:start]
    suffix = pattern[end + 1 :]
    out: list[str] = []
    for alt in parts:
        sub = _expand_braces(prefix + alt + suffix, limit=limit - len(out))
        if sub is None:
            return None
        out.extend(sub)
        if len(out) > limit:
            return None
    return out


def _single_glob_overlaps_dir(pattern: str, target_dir: str) -> bool:
    norm = posixpath.normpath(pattern.replace("\\", "/")).strip("/")
    if norm in ("", ".", "..") or norm.startswith("../"):
        return True
    if norm in (".worktrees", ".claude/worktrees") or norm.startswith((".worktrees/", ".claude/worktrees/")):
        return True
    p_parts = norm.split("/")
    t_parts = target_dir.strip("/").split("/")
    for idx, seg in enumerate(p_parts):
        if seg == "**":
            return True
        if idx >= len(t_parts):
            return True
        # Translate Rust globset caret negation `[^...]` to fnmatch `[!...]`.
        seg_fn = re.sub(r"\[\^", "[!", seg)
        if not fnmatch.fnmatchcase(t_parts[idx], seg_fn):
            return False
    return True


def scope_overlaps_dir(scope_rel: str, target_dir: str) -> bool:
    """Return True if repo-relative directory/glob `scope_rel` could match
    `target_dir` or any file beneath it (handles `{a/b,c/d}`, `[^...]`, `**`,
    ancestors `..`, and `.worktrees`)."""
    norm_raw = scope_rel.replace("\\", "/").strip()
    if not norm_raw or norm_raw == ".":
        return True
    expanded = _expand_braces(norm_raw)
    if expanded is None:
        return True  # fail conservatively on malformed/huge brace globs
    return any(_single_glob_overlaps_dir(pat, target_dir) for pat in expanded)


def split_glob_literal_prefix(path_str: str, cwd: str) -> tuple[str, str, bool]:
    """Split `path_str` into `(abs_literal_dir, tail_glob, has_glob)`.
    For non-glob paths, returns `(abs_path, "", False)`."""
    p = path_str.replace("\\", "/")
    has_glob = any(ch in p for ch in GLOB_CHARS)
    if not has_glob:
        ap = os.path.normpath(p if os.path.isabs(p) else os.path.join(cwd, p)).replace("\\", "/")
        return ap, "", False
    is_abs = p.startswith("/")
    parts = [seg for seg in p.split("/") if seg]
    lit_parts: list[str] = []
    tail_parts: list[str] = []
    for i, seg in enumerate(parts):
        if any(ch in seg for ch in GLOB_CHARS):
            tail_parts = parts[i:]
            break
        lit_parts.append(seg)
    if is_abs:
        lit_raw = "/" + "/".join(lit_parts)
    else:
        lit_raw = os.path.join(cwd, *lit_parts) if lit_parts else cwd
    abs_lit = os.path.normpath(lit_raw).replace("\\", "/")
    return abs_lit, "/".join(tail_parts), True


def scope_spec_overlaps_dir(spec: str, cwd: str, roots: list[str], target_dir: str) -> bool:
    """Check whether raw directory/glob `spec` (relative, absolute, ancestor,
    symlinked, or worktree-relative) overlaps `target_dir` inside any of `roots`."""
    abs_lit, tail_glob, has_glob = split_glob_literal_prefix(spec, cwd)
    real_lit = resolve_existing_symlinks(abs_lit).replace("\\", "/")
    lit_cands = [abs_lit] + ([real_lit] if real_lit != abs_lit else [])
    norm_roots = sorted(
        {os.path.normpath(r).replace("\\", "/") for r in roots if r}
        | {os.path.realpath(r).replace("\\", "/") for r in roots if r and os.path.exists(r)},
        key=len,
        reverse=True,
    )
    target = target_dir.strip("/")
    for lit in lit_cands:
        for r in norm_roots:
            r_slash = r.rstrip("/") + "/"
            if lit == r:
                if scope_overlaps_dir(tail_glob or ".", target):
                    return True
                break
            if lit.startswith(r_slash):
                rel_lit = strip_worktree_prefix(lit[len(r_slash):])
                full_rel = f"{rel_lit}/{tail_glob}" if (rel_lit and tail_glob) else (rel_lit or tail_glob)
                if scope_overlaps_dir(full_rel, target):
                    return True
                break
            # Strict ancestor of repo root (e.g. `..`, `/`, `/home/.../Development/**`, or symlink to ancestor)
            lit_slash = "/" if lit == "/" else lit.rstrip("/") + "/"
            if r.startswith(lit_slash):
                if not has_glob:
                    return True
                rel_root = r[len(lit_slash):]
                full_target = f"{rel_root}/{target}" if rel_root else target
                if scope_overlaps_dir(tail_glob, full_target):
                    return True
    return False


def _combine_base_and_glob(base_p: str, glob_p: str) -> list[str]:
    """Combine a base directory with a gitignore/globset filter safely:
    - Negated globs (`!src/api/**`) exclude rather than narrow -> keep `base_p`.
    - Root-anchored globs (`/config/production/**`) anchor to `base_p` (not filesystem `/`).
    - Bare filename globs (`*.rs`) or leading-wildcard globs (`**/*.rs`) search recursively
      under `base_p` -> keep `base_p` so subdirectories are never skipped.
    - Globs containing `..` check BOTH `base_p` and the joined path so `..` can neither
      escape out of `base_p` into a protected path nor erase a protected `base_p`."""
    if not glob_p or glob_p.startswith("!"):
        return [base_p or "."]
    glob_rel = glob_p.replace("\\", "/").lstrip("/")
    if not glob_rel or glob_rel.startswith(("**", "*")) or "/" not in glob_rel:
        return [base_p or "."]
    joined = posixpath.join(base_p, glob_rel) if base_p else glob_rel
    if ".." in glob_rel.split("/"):
        return [base_p or ".", joined]
    return [joined]


def expand_ast_edit_specs(ti: dict) -> list[str]:
    """Extract normalized target specs from an `ast_edit` tool_input dict."""
    specs: list[str] = []
    base_p = str(ti.get("path") or ti.get("file_path") or "").strip()
    glob_p = str(ti.get("glob") or "").strip()
    raw_paths = [p.strip() for p in (ti.get("paths") or []) if isinstance(p, str) and p.strip()] if isinstance(ti.get("paths"), list) else []
    if raw_paths:
        for p in raw_paths:
            if glob_p and not base_p:
                specs.extend(_combine_base_and_glob(p, glob_p))
            else:
                specs.append(p)
    if base_p or (glob_p and not raw_paths):
        specs.extend(_combine_base_and_glob(base_p, glob_p))
    return specs


def _unquote_diff_path(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        buf = bytearray()
        i = 0
        n = len(inner)
        while i < n:
            ch = inner[i]
            if ch == "\\" and i + 1 < n:
                nxt = inner[i + 1]
                if nxt in ('"', "\\"):
                    buf.extend(nxt.encode("utf-8"))
                    i += 2
                    continue
                if nxt == "t":
                    buf.append(ord("\t"))
                    i += 2
                    continue
                if nxt == "n":
                    buf.append(ord("\n"))
                    i += 2
                    continue
                # Restrict octal escapes strictly to valid byte range 000..377 (<= 255).
                if nxt in "0123" and i + 3 < n and all(c in "01234567" for c in inner[i + 2 : i + 4]):
                    buf.append(int(inner[i + 1 : i + 4], 8))
                    i += 4
                    continue
            buf.extend(ch.encode("utf-8"))
            i += 1
        return buf.decode("utf-8", errors="surrogateescape")
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1]
    return s


def _clean_path(raw: str, *, strip_ab: bool = False, strip_ts: bool = False, strip_all_suffix: bool = False) -> str:
    s = raw.strip()
    if not s:
        return ""
    if strip_ts:
        if s.startswith('"'):
            m = re.match(r'^("(?:[^"\\]|\\.)*")(?:\s+.*)?$', s)
            if m:
                s = m.group(1)
        else:
            s = s.split("\t", 1)[0]
            s = _SPACE_TS_RE.sub("", s).strip()
    if strip_all_suffix:
        s = re.sub(r"\s+all$", "", s).strip()
    s = _unquote_diff_path(s).strip()
    if strip_ab and (s.startswith("a/") or s.startswith("b/")):
        s = s[2:]
    if not s or s == "/dev/null":
        return ""
    return s


def _looks_like_magic_path(cand: str) -> bool:
    if not cand or cand.startswith(("#", "*")):
        return False
    return "/" in cand or bool(re.search(r"\.[A-Za-z0-9]{1,8}$", cand))


def _parse_diff_git_line(line: str) -> tuple[str, str] | None:
    m = _DIFF_GIT_RE.match(line)
    if m:
        return _clean_path(m.group(1), strip_ab=True), _clean_path(m.group(2), strip_ab=True)
    if line.startswith("diff --git a/") and " b/" in line:
        rest = line[len("diff --git "):]
        left, right = rest.split(" b/", 1)
        return _clean_path(left, strip_ab=True), _clean_path("b/" + right, strip_ab=True)
    return None


def parse_patch(patch_text: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Envelope-aware patch/edit parser returning `(all_paths, entries_with_added_content)`.

    Tracks the active envelope (`apply_patch`, `sloppy`, `hashline`, `git_unified`,
    `magic`) plus unified hunk line counts (`@@ -a,b +c,d @@`) so body lines inside
    one dialect cannot hijack `cur_path` using another dialect's syntax. Structured
    diff headers may supersede `magic` (so `# comment` preambles never lock out
    subsequent diffs) while still preserving any `# <path>` already recorded.
    """
    all_paths: list[str] = []
    entries: list[tuple[str, list[str]]] = []
    envelope: str | None = None
    cur_path: str | None = None
    cur_mode: str | None = None  # "unified" | "add" | "verbatim" | "delete"
    cur_lines: list[str] = []
    hunk_old = 0
    hunk_new = 0
    in_put = False

    def _record(p: str) -> None:
        if p and p not in all_paths:
            all_paths.append(p)

    def _flush() -> None:
        nonlocal cur_lines
        if cur_path and cur_lines:
            entries.append((cur_path, ["\n".join(cur_lines)]))
        cur_lines = []

    for line in patch_text.splitlines():
        # Strict envelope boundaries: never strip leading spaces (unified context lines start with ' ')
        # and never switch envelopes mid-body of hashline/sloppy/git_unified.
        if envelope in (None, "magic", "apply_patch") and line.rstrip() == "*** Begin Patch":
            _flush()
            envelope = "apply_patch"
            cur_path = None
            cur_mode = None
            hunk_old = hunk_new = 0
            continue

        if envelope == "apply_patch" and line.rstrip() == "*** End Patch":
            _flush()
            envelope = None
            cur_path = None
            cur_mode = None
            hunk_old = hunk_new = 0
            continue

        # 1. Codex apply_patch & OMP sloppy file directives
        if envelope in (None, "magic", "apply_patch", "sloppy"):
            m = _APPLY_FILE_RE.match(line)
            if m:
                _flush()
                kind = m.group(1)
                p = _clean_path(m.group(2), strip_all_suffix=(kind == "Edit"))
                _record(p)
                cur_path = p or None
                hunk_old = hunk_new = 0
                if kind == "Edit":
                    envelope = "sloppy"
                    cur_mode = "verbatim"
                else:
                    envelope = "apply_patch"
                    cur_mode = "add" if kind == "Add" else ("delete" if kind == "Delete" else "unified")
                continue

            m = _APPLY_MOVE_RE.match(line)
            if m and envelope in ("apply_patch", "sloppy"):
                p = _clean_path(m.group(1))
                _record(p)
                if p:
                    _flush()
                    cur_path = p
                continue

            if envelope in ("apply_patch", "sloppy") and line.startswith("*** "):
                continue

        # 2. OMP default hashline directives (`[path#TAG]`, `MV <dest>`)
        if envelope in (None, "magic", "hashline"):
            m = _HASHLINE_HDR_RE.match(line)
            if m:
                _flush()
                envelope = "hashline"
                p = _clean_path(m.group(1))
                _record(p)
                cur_path = p or None
                cur_mode = "verbatim"
                in_put = False
                continue

            m = _HASHLINE_MV_RE.match(line)
            if m and envelope == "hashline":
                p = _clean_path(m.group(1))
                _record(p)
                if p and not in_put:
                    _flush()
                    cur_path = p
                continue

        # 3. Standard git / GNU unified diff headers (never inside an active @@ hunk!)
        if envelope in (None, "magic", "git_unified"):
            in_hunk = hunk_old > 0 or hunk_new > 0
            if not in_hunk:
                dg = _parse_diff_git_line(line)
                if dg:
                    _flush()
                    envelope = "git_unified"
                    p1, p2 = dg
                    _record(p1)
                    _record(p2)
                    cur_path = p2 or p1 or None
                    cur_mode = "unified"
                    continue

                m = _RENAME_RE.match(line)
                if m and envelope == "git_unified":
                    direction = m.group(1)
                    p = _clean_path(m.group(2))
                    _record(p)
                    if direction == "to" and p:
                        _flush()
                        cur_path = p
                        cur_mode = "unified"
                    continue

                m = _UNIFIED_HDR_RE.match(line)
                if m:
                    envelope = "git_unified"
                    marker = m.group(1)
                    p = _clean_path(m.group(2), strip_ab=True, strip_ts=True)
                    _record(p)
                    if marker == "+++":
                        _flush()
                        cur_path = p or None
                        cur_mode = "unified"
                    elif cur_path is None and p:
                        cur_path = p
                        cur_mode = "unified"
                    continue

            mh = _HUNK_HDR_RE.match(line)
            if mh and envelope == "git_unified":
                hunk_old = int(mh.group(2)) if mh.group(2) is not None else 1
                hunk_new = int(mh.group(4)) if mh.group(4) is not None else 1
                continue

        # 4. OMP magic mode (`# <path>`) — active only when not inside a structured envelope
        if envelope in (None, "magic"):
            m = _MAGIC_HDR_RE.match(line)
            if m:
                cand = _clean_path(m.group(1))
                if _looks_like_magic_path(cand):
                    _flush()
                    envelope = "magic"
                    _record(cand)
                    cur_path = cand
                    cur_mode = "verbatim"
                    continue

        if not cur_path or cur_mode == "delete":
            continue

        if cur_mode == "unified":
            if envelope == "git_unified" and (hunk_old > 0 or hunk_new > 0):
                if line.startswith("+"):
                    hunk_new = max(0, hunk_new - 1)
                    cur_lines.append(line[1:])
                elif line.startswith("-"):
                    hunk_old = max(0, hunk_old - 1)
                elif line == "" or line.startswith(" "):
                    hunk_old = max(0, hunk_old - 1)
                    hunk_new = max(0, hunk_new - 1)
                elif line.startswith("\\"):
                    pass  # "\ No newline at end of file"
                else:
                    hunk_old = hunk_new = 0
            elif line.startswith("+") and (envelope == "apply_patch" or not line.startswith("+++")):
                cur_lines.append(line[1:])
        elif cur_mode == "add":
            cur_lines.append(line[1:] if line.startswith("+") else line)
        elif cur_mode == "verbatim":
            if re.match(r"^PUT\s+[<>=0-9]", line):
                in_put = True
            elif not line.startswith("@@"):
                cur_lines.append(line)

    _flush()
    return all_paths, entries


def extract_patch_paths(patch_text: str) -> list[str]:
    return parse_patch(patch_text)[0]


def extract_patch_entries(patch_text: str) -> list[tuple[str, list[str]]]:
    return parse_patch(patch_text)[1]

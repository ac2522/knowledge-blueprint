#!/usr/bin/env python3
"""Cross-platform 1-command bootstrap & verifier for the Portable Agent Harness.

- Ensures `CLAUDE.md`, `.agents/skills`, and `.claude/agents/*.md` symlink cleanly
  to their canonical sources (`AGENTS.md`, `.claude/skills`, `knowledge/roles/*.md`).
  Pass `--copy-fallback` on Windows systems without symlink privileges.
- Sets `git config core.hooksPath .githooks` (when inside a git repo).
- Marks `.githooks/*`, `harness/hooks/*.py`, and `scripts/*.{sh,py}` executable on POSIX.
- Runs `eval-routing.py`, `hooks_test.py`, and `qbox_test.py` to prove everything works.
"""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _ensure_link(link_path: Path, rel_target: str, *, copy_fallback: bool) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    target_abs = (link_path.parent / rel_target).resolve()
    if not target_abs.exists():
        raise FileNotFoundError(f"canonical target missing for {link_path}: {target_abs}")

    if not copy_fallback:
        if link_path.is_symlink():
            if os.readlink(link_path) == rel_target:
                return
            link_path.unlink()
        elif link_path.exists():
            if link_path.is_dir():
                shutil.rmtree(link_path)
            else:
                link_path.unlink()
        try:
            os.symlink(rel_target, link_path, target_is_directory=target_abs.is_dir())
            return
        except OSError as exc:
            print(f"WARN: symlink failed ({exc}); falling back to copy for {link_path}", file=sys.stderr)

    # Copy fallback (e.g. Windows without Developer Mode)
    if link_path.is_symlink() or link_path.is_file():
        link_path.unlink()
    elif link_path.is_dir():
        shutil.rmtree(link_path)
    if target_abs.is_dir():
        shutil.copytree(target_abs, link_path)
    else:
        shutil.copy2(target_abs, link_path)


def _chmod_x(path: Path) -> None:
    if os.name == "nt" or not path.is_file():
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Bootstrap and verify the portable agent harness")
    ap.add_argument("--copy-fallback", action="store_true", help="Copy mirrored files instead of symlinking (Windows)")
    ap.add_argument("--skip-tests", action="store_true", help="Skip running harness self-tests")
    args = ap.parse_args(argv)

    # 1. Symlink / mirror canonical paths across Claude Code, Codex, and OMP
    _ensure_link(ROOT / "CLAUDE.md", "AGENTS.md", copy_fallback=args.copy_fallback)
    _ensure_link(ROOT / ".agents" / "skills", "../.claude/skills", copy_fallback=args.copy_fallback)

    roles_dir = ROOT / "knowledge" / "roles"
    for role_md in sorted(roles_dir.glob("*.md")):
        _ensure_link(
            ROOT / ".claude" / "agents" / role_md.name,
            f"../../knowledge/roles/{role_md.name}",
            copy_fallback=args.copy_fallback,
        )

    # 2. Ensure executable bits on POSIX
    for pattern in (".githooks/*", "harness/hooks/*.py", "scripts/*.py", "scripts/*.sh"):
        for p in ROOT.glob(pattern):
            _chmod_x(p)

    # 3. Configure git hooksPath if inside a git repository
    if (ROOT / ".git").exists():
        subprocess.run(["git", "-C", str(ROOT), "config", "core.hooksPath", ".githooks"], check=True)
        print("Configured git core.hooksPath = .githooks")
    else:
        print("Note: not a git repo yet — run `git init && git config core.hooksPath .githooks` after copying.")

    if args.skip_tests:
        print("Setup complete (tests skipped).")
        return 0

    # 4. Run deterministic self-tests
    for cmd in (
        [sys.executable, str(ROOT / "scripts" / "eval-routing.py")],
        [sys.executable, str(ROOT / "harness" / "hooks" / "hooks_test.py")],
        [sys.executable, str(ROOT / "scripts" / "qbox_test.py")],
    ):
        print(f"Running: {' '.join(cmd)}")
        res = subprocess.run(cmd, cwd=str(ROOT))
        if res.returncode != 0:
            return res.returncode

    print("PASS: Portable agent harness bootstrap and all self-tests succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

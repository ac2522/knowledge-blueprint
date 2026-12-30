#!/usr/bin/env python3
"""Language-agnostic deterministic diff anti-gaming & bloat audit for check-fast & reviewers.

Inspects `git diff <base>...HEAD` (plus working tree/staged when dirty) and
surfaces objective signals reviewers must inspect:
- Deleted tests (net drop per file across Python, TS/JS, Go, Rust, Java, C#)
- Newly skipped/ignored tests (`@pytest.mark.skip`, `.skip(`, `t.Skip(`, `#[ignore]`, `[Skip]`, `@Disabled`)
- Newly silenced linters/typechecks (`# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`, `#[allow(clippy::`, `//nolint`)
- Widened timeout/budget edits in test files
- Modified existing code files exceeding +400 net LOC
- Total non-doc/non-asset code diff exceeding 800 net LOC

Exits 0 (advisory receipt) by default; exits 1 with `--strict` when deleted
tests or bare skipped/ignored tests are found (override: `ALLOW_TEST_DELETE=1`).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

TEST_DEF_RE = re.compile(
    r"(?:^\s*(?:async\s+)?def\s+test_[A-Za-z0-9_]+\s*\("
    r"|^\s*(?:it|test)\s*\(\s*['\"`]"
    r"|^\s*func\s+Test[A-Za-z0-9_]+\s*\("
    r"|^\s*#\[(?:tokio::)?test(?:\s*\([^)]*\))?\]"
    r"|^\s*@(?:Test|Fact|Theory)\b)"
)
SKIP_TEST_RE = re.compile(
    r"(?:@pytest\.mark\.(?:skip|xfail)\b|unittest\.skip\b"
    r"|\b(?:it|test|describe)\.skip\s*\("
    r"|\bt\.Skip(?:f|Now)?\s*\("
    r"|^\s*#\[ignore(?:\s*=\s*\"([^\"]*)\")?\]"
    r"|@(?:Disabled|Ignore)\b|\[Fact\s*\(\s*Skip\s*=)"
)
LINT_SILENCE_RE = re.compile(
    r"(?:#\s*noqa\b|#\s*type:\s*ignore\b|eslint-disable|@ts-(?:ignore|nocheck|expect-error)"
    r"|#!?\[allow\([^)]*(?:clippy::|dead_code|warnings)[^)]*\)\]|//\s*nolint\b|@SuppressWarnings)"
)
TIMEOUT_RE = re.compile(r"\b(?:timeout|TIMEOUT|MAX_BUDGET|BUDGET|Duration::from_(?:secs|millis)|setTimeout)\b")
DOC_OR_ASSET_EXTS = {
    ".md", ".json", ".html", ".css", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".lock", ".yaml", ".yml",
}


def analyze_unified_diff(diff_text: str) -> dict[str, Any]:
    current_file = ""
    file_stats: dict[str, dict[str, Any]] = {}
    added_skips: list[dict[str, str]] = []
    added_silences: list[dict[str, str]] = []
    timeout_edits: set[str] = set()

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current_file = m.group(2) if m else ""
            if current_file and current_file not in file_stats:
                file_stats[current_file] = {
                    "added": 0, "removed": 0, "new_file": False,
                    "tests_added": 0, "tests_removed": 0,
                }
            continue
        if not current_file:
            continue
        if line.startswith("new file mode "):
            file_stats[current_file]["new_file"] = True
            continue
        if line.startswith(("--- ", "+++ ", "@@ ", "index ", "Binary files ")):
            continue

        ext = Path(current_file).suffix.lower()
        is_code = ext not in DOC_OR_ASSET_EXTS
        st = file_stats[current_file]
        if line.startswith("+"):
            body = line[1:]
            st["added"] += 1
            if is_code:
                if TEST_DEF_RE.search(body):
                    st["tests_added"] += 1
                if SKIP_TEST_RE.search(body):
                    added_skips.append({"file": current_file, "line": body.strip()[:120]})
                if LINT_SILENCE_RE.search(body):
                    added_silences.append({"file": current_file, "line": body.strip()[:120]})
                if TIMEOUT_RE.search(body) and ("test" in current_file.lower() or "spec" in current_file.lower()):
                    timeout_edits.add(current_file)
        elif line.startswith("-"):
            body = line[1:]
            st["removed"] += 1
            if is_code and TEST_DEF_RE.search(body):
                st["tests_removed"] += 1

    deleted_tests: list[dict[str, Any]] = []
    large_modified_files: list[dict[str, Any]] = []
    total_code_net = 0
    total_code_added = 0

    for path, st in sorted(file_stats.items()):
        ext = Path(path).suffix.lower()
        if ext in DOC_OR_ASSET_EXTS:
            continue
        net = st["added"] - st["removed"]
        total_code_net += net
        total_code_added += st["added"]
        net_tests = st["tests_added"] - st["tests_removed"]
        if net_tests < 0:
            deleted_tests.append({"file": path, "net_delta": net_tests})
        if not st["new_file"] and net > 400:
            large_modified_files.append({"file": path, "net_loc": net})

    return {
        "files_changed": len(file_stats),
        "total_code_added": total_code_added,
        "total_code_net": total_code_net,
        "oversized_diff": total_code_net > 800,
        "deleted_tests": deleted_tests,
        "added_skips": added_skips,
        "added_lint_silences": added_silences,
        "test_timeout_edits": sorted(timeout_edits),
        "large_modified_files": large_modified_files,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic diff anti-gaming & bloat audit")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--strict", action="store_true", help="Exit 1 on deleted or skipped tests")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    base = args.base
    # Fall back gracefully when repo has no remote origin yet
    if subprocess.run(["git", "rev-parse", "--verify", f"{base}^{{commit}}"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL).returncode != 0:
        base = "HEAD"
    diff_text = subprocess.check_output(["git", "diff", "-U0", base], text=True, errors="replace")
    report = analyze_unified_diff(diff_text)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        flags = (
            len(report["deleted_tests"])
            + len(report["added_skips"])
            + len(report["added_lint_silences"])
            + len(report["large_modified_files"])
            + (1 if report["oversized_diff"] else 0)
        )
        print(
            f"diff-audit (base={base}): files={report['files_changed']} "
            f"code_net={report['total_code_net']:+d} flags={flags}"
        )
        for d in report["deleted_tests"]:
            print(f"  FLAG deleted_tests: {d['file']} ({d['net_delta']})")
        for s in report["added_skips"]:
            print(f"  FLAG skipped_test: {s['file']}: {s['line']}")
        for s in report["added_lint_silences"]:
            print(f"  FLAG lint_silence: {s['file']}: {s['line']}")
        for f in report["large_modified_files"]:
            print(f"  FLAG large_file: {f['file']} (+{f['net_loc']} net LOC)")
        if report["oversized_diff"]:
            print(f"  FLAG oversized_diff: total net code +{report['total_code_net']} LOC (>800)")

    if args.strict and os.environ.get("ALLOW_TEST_DELETE") != "1":
        if report["deleted_tests"] or report["added_skips"]:
            print("FAIL: diff-audit --strict blocked deleted or skipped tests (set ALLOW_TEST_DELETE=1 only with owner approval)", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

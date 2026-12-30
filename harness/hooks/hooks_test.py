#!/usr/bin/env python3
"""Self-contained unit tests for all canonical hooks & OMP extension adapter."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HOOKS_DIR = ROOT / "harness" / "hooks"


def run_hook(script: str, payload: dict | str, *, env_extra: dict[str, str] | None = None, cwd: str | None = None):
    env = os.environ.copy()
    env.pop("OWNER_PROTECTED_OK", None)
    env.pop("OWNER_OVERRIDE_OK", None)
    env["CLAUDE_PROJECT_DIR"] = str(ROOT)
    if env_extra:
        env.update(env_extra)
    stdin_text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(HOOKS_DIR / script)],
        input=stdin_text,
        text=True,
        capture_output=True,
        env=env,
        cwd=cwd or str(ROOT),
        check=False,
    )


class DangerousCmdsTests(unittest.TestCase):
    def test_blocks_destructive_git_and_polling_and_bad_rm(self):
        blocked = [
            "rm -rf src/",
            "rm -rf $WT",
            "git reset --hard HEAD~1",
            "git clean -fd",
            "git push --force origin feature",
            "git commit --no-verify -m x",
            "git commit -nm x",
            "git -c core.hooksPath=/tmp push",
            "sleep 45",
            "while true; do sleep 0.5; done",
            "timeout 7000 bash -c 'until false; do sleep 0.9; done'",
        ]
        for cmd in blocked:
            res = run_hook("block-dangerous-cmds.py", {"tool_name": "Bash", "tool_input": {"command": cmd}})
            self.assertEqual(res.returncode, 2, f"expected block for: {cmd!r}")

    def test_allows_safe_commands_and_scratch_rm(self):
        # Test root-relative scratch paths from a canonical project root cwd
        allowed = [
            "git status",
            "git push --force-with-lease origin feature/x",
            "rm -rf /tmp/my-scratch-dir",
            "rm -rf .worktrees/slot-0/build",
            "sleep 2",
            "python3 - <<'EOF'\n# git reset --hard inside heredoc comment\nprint('ok')\nEOF",
        ]
        for cmd in allowed:
            res = run_hook(
                "block-dangerous-cmds.py",
                {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/workspace/my-project"},
                env_extra={"CLAUDE_PROJECT_DIR": "/workspace/my-project"},
            )
            self.assertEqual(res.returncode, 0, f"unexpected block for {cmd!r}: {res.stderr}")
        # Also verify scratch cleanup inside a worktree slot works while `rm -rf src/` is blocked
        r_ok = run_hook(
            "block-dangerous-cmds.py",
            {"tool_name": "Bash", "tool_input": {"command": "rm -rf build"}, "cwd": "/workspace/my-project/.worktrees/slot-0"},
            env_extra={"CLAUDE_PROJECT_DIR": "/workspace/my-project"},
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        r_bad = run_hook(
            "block-dangerous-cmds.py",
            {"tool_name": "Bash", "tool_input": {"command": "rm -rf src/"}, "cwd": "/workspace/my-project/.worktrees/slot-0"},
            env_extra={"CLAUDE_PROJECT_DIR": "/workspace/my-project"},
        )
        self.assertEqual(r_bad.returncode, 2)

    def test_fails_closed_on_malformed_json(self):
        res = run_hook("block-dangerous-cmds.py", "{bad json")
        self.assertEqual(res.returncode, 2)


class ProtectPathsTests(unittest.TestCase):
    def test_blocks_configured_protected_paths_across_claude_codex_omp_formats(self):
        cases = [
            {"tool_name": "Write", "tool_input": {"file_path": str(ROOT / "config/production/db.yaml")}},
            {"tool_name": "Edit", "tool_input": {"file_path": "billing/pricing/tiers.json"}},
            {
                "tool_name": "apply_patch",
                "tool_input": {"input": "*** Begin Patch\n*** Update File: infra/terraform/prod/main.tf\n@@\n+x\n*** End Patch\n"},
            },
            {
                "tool_name": "apply_patch",
                "tool_input": {"input": "[billing/pricing/rates.py#A1]\nprice = 1\n"},
            },
            {"tool_name": "ast_edit", "tool_input": {"paths": ["config/**"]}},
        ]
        for payload in cases:
            res = run_hook("protect-paths.py", payload)
            self.assertEqual(res.returncode, 2, f"expected block for {payload!r}")

    def test_allows_override_and_non_protected_paths(self):
        r1 = run_hook("protect-paths.py", {"tool_name": "Edit", "tool_input": {"file_path": "src/core/app.py"}})
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = run_hook(
            "protect-paths.py",
            {"tool_name": "Edit", "tool_input": {"file_path": "billing/pricing/tiers.json"}},
            env_extra={"OWNER_PROTECTED_OK": "1"},
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)

    def test_fails_closed_on_empty_target_and_bad_json(self):
        self.assertEqual(run_hook("protect-paths.py", "{not json").returncode, 2)
        self.assertEqual(run_hook("protect-paths.py", {"tool_name": "Edit", "tool_input": {}}).returncode, 2)


class JitContextTests(unittest.TestCase):
    def test_fires_once_per_domain_and_silences_when_doc_already_read(self):
        sid = f"test-jit-{os.getpid()}-a"
        p = {"session_id": sid, "tool_name": "Edit", "tool_input": {"file_path": "src/core/service.py"}}
        r1 = run_hook("jit-context.py", p)
        self.assertEqual(r1.returncode, 0)
        out1 = json.loads(r1.stdout)
        self.assertIn("knowledge/primitives.md", out1["hookSpecificOutput"]["additionalContext"])

        # Second touch in same session stays silent
        r2 = run_hook("jit-context.py", p)
        self.assertEqual(r2.stdout.strip(), "")

        # New session that reads canonical doc first stays silent
        sid2 = f"test-jit-{os.getpid()}-b"
        run_hook("jit-context.py", {"session_id": sid2, "tool_name": "Read", "tool_input": {"file_path": "docs/threat-model.md"}})
        r3 = run_hook("jit-context.py", {"session_id": sid2, "tool_name": "Edit", "tool_input": {"file_path": "migrations/001.sql"}})
        self.assertEqual(r3.stdout.strip(), "")


class RenderStatusTests(unittest.TestCase):
    def test_prints_lean_status_plain_and_codex_json(self):
        r_plain = subprocess.run(
            [sys.executable, str(HOOKS_DIR / "render-status.py"), "--print"],
            capture_output=True, text=True, cwd=str(ROOT), check=True,
        )
        self.assertIn("# Workspace Status (live)", r_plain.stdout)
        self.assertLess(len(r_plain.stdout.encode("utf-8")), 700)

        r_codex = subprocess.run(
            [sys.executable, str(HOOKS_DIR / "render-status.py"), "--codex", "--print"],
            input=json.dumps({"cwd": str(ROOT)}),
            capture_output=True, text=True, cwd=str(ROOT), check=True,
        )
        doc = json.loads(r_codex.stdout)
        self.assertEqual(doc["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Question Box:", doc["hookSpecificOutput"]["additionalContext"])


class OmpAdapterTests(unittest.TestCase):
    def test_omp_extension_delegates_to_python_hooks(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        # harness-hooks.ts is valid ES module JS (type-free with @ts-nocheck),
        # so load it via a sibling temp .mjs copy to verify real Node execution on any Node >= 18.
        ext_src = (ROOT / ".omp" / "extensions" / "harness-hooks.ts").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mod_path = td_path / "harness-hooks.mjs"
            # Point EXTENSION_REPO_ROOT to real starter ROOT for the temp module test
            mod_path.write_text(ext_src, encoding="utf-8")
            runner = td_path / "run.mjs"
            runner.write_text(
                f"""
import harnessHooks from {json.dumps(str(mod_path))};
const handlers = {{}};
const pi = {{ on(ev, fn) {{ handlers[ev] = fn; }} }};
harnessHooks(pi);
const ctx = {{ cwd: {json.dumps(str(ROOT))}, sessionManager: {{ getSessionId: () => 'omp-unit-test-{os.getpid()}' }} }};
const blockedBash = handlers.tool_call({{ toolName: 'bash', input: {{ command: 'git reset --hard' }} }}, ctx);
const blockedEdit = handlers.tool_call({{ toolName: 'write', input: {{ path: 'config/production/app.yaml', content: 'x' }} }}, ctx);
const blockedHashline = handlers.tool_call({{ toolName: 'edit', input: {{ input: '[billing/pricing/rates.py#A1]\\nprice=1\\n' }} }}, ctx);
const allowedEdit = handlers.tool_call({{ toolName: 'edit', input: {{ path: 'src/core/ok.py' }} }}, ctx);
const jitRes = handlers.tool_result({{ toolName: 'edit', input: {{ path: 'src/core/ok.py' }} }}, ctx);
console.log(JSON.stringify({{ blockedBash, blockedEdit, blockedHashline, allowedEdit, jitRes }}));
""",
                encoding="utf-8",
            )
            res = subprocess.run([node, str(runner)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertTrue(out["blockedBash"]["block"])
            self.assertTrue(out["blockedEdit"]["block"])
            self.assertTrue(out["blockedHashline"]["block"])
            self.assertIsNone(out.get("allowedEdit"))
            self.assertIn("primitives.md", out["jitRes"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()

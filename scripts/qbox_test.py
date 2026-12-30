#!/usr/bin/env python3
"""End-to-end tests for scripts/qbox.py (Email & Microsoft Teams workflow)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QBOX = ROOT / "scripts" / "qbox.py"


class QBoxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name) / "state"
        self.settled = Path(self.tmp.name) / "decisions-settled.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_qbox(self, *args: str, stdin_text: str | None = None):
        cmd = [
            sys.executable,
            str(QBOX),
            "--state-dir", str(self.state_dir),
            "--settled-file", str(self.settled),
            *args,
        ]
        return subprocess.run(cmd, input=stdin_text, text=True, capture_output=True, check=False)

    def test_full_email_and_teams_roundtrip_with_parking_and_resume(self):
        # 1. Ask two plain-language questions (core + detail)
        r1 = self.run_qbox(
            "ask",
            "--title", "Retry policy when upstream billing times out",
            "--context", "Earlier you decided billing writes must never duplicate. When upstream times out, how should we handle retries?",
            "--option", "Fail fast and dead-letter after 3 tries (Recommended)",
            "--option", "Hold in queue and retry with backoff up to 24h",
            "--priority", "core",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertIn("Created Q0001", r1.stdout)

        r2 = self.run_qbox(
            "ask",
            "--title", "Keep legacy BOM stripping for rare CSV uploads",
            "--context", "A few manual quarterly uploads include a UTF-8 BOM.",
            "--option", "Strip BOM silently on upload (Recommended)",
            "--option", "Reject files with BOM",
            "--priority", "detail",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("Created Q0002", r2.stdout)

        # 2. Safe in-place revision requires exact --replaces title match
        bad_rev = self.run_qbox(
            "ask", "--id", "Q0002", "--replaces", "wrong title",
            "--title", "New title", "--context", "ctx", "--option", "A", "--option", "B",
        )
        self.assertNotEqual(bad_rev.returncode, 0)
        ok_rev = self.run_qbox(
            "ask", "--id", "Q0002", "--replaces", "Keep legacy BOM stripping for rare CSV uploads",
            "--title", "Strip UTF-8 BOM on rare manual CSV uploads?",
            "--context", "Quarterly finance uploads occasionally include a UTF-8 BOM.",
            "--option", "Strip BOM silently (Recommended)",
            "--option", "Reject files with BOM",
            "--priority", "detail",
        )
        self.assertEqual(ok_rev.returncode, 0, ok_rev.stderr)

        # 3. Claim and park a blocked task waiting on BOTH Q0001 and Q0002
        self.assertEqual(self.run_qbox("claim", "billing-retry", "--area", "billing", "--branch", "feat/billing-retry").returncode, 0)
        self.assertNotEqual(self.run_qbox("claim", "billing-retry", "--area", "other").returncode, 0)  # conflict!
        blk = self.run_qbox(
            "block",
            "--task", "billing-retry",
            "--qid", "Q0001", "--qid", "Q0002",
            "--summary", "Waiting on retry policy + CSV BOM rule",
            "--branch", "feat/billing-retry",
            "--claim", "billing-retry",
            "--provider", "claude",
            "--session-id", "sess-abc-123",
        )
        self.assertEqual(blk.returncode, 0, blk.stderr)
        self.assertIn("(no ready-to-resume tasks)", self.run_qbox("ready").stdout)

        # 4. Export Microsoft Teams & Email digests
        dig_teams = self.run_qbox("digest", "--format", "teams", "--mark-sent")
        self.assertEqual(dig_teams.returncode, 0, dig_teams.stderr)
        self.assertIn("**[Q0001] [CORE]", dig_teams.stdout)
        self.assertIn("**[Q0002] [EDGE-CASE]", dig_teams.stdout)
        self.assertIn("Q0001: ", dig_teams.stdout)

        # --unsent now empty since both were marked sent
        self.assertIn("(no open questions to export)", self.run_qbox("digest", "--unsent").stdout)

        # 5. Ingest a messy real-world Email/Teams reply block!
        reply_blob = """
Jordan (10:14 AM):
> [Q0001] Retry policy when upstream billing times out
Q0001: A - make max retries configurable per tenant
also log dead-letter count to metrics

[Q0002]: B - reject with a clear error message telling them to re-save as plain UTF-8

On Tue, Dec 30 wrote:
> older quoted thread
"""
        ing = self.run_qbox("ingest", "-", stdin_text=reply_blob)
        self.assertEqual(ing.returncode, 0, ing.stderr)
        self.assertIn("Fail fast and dead-letter after 3 tries (Recommended)", ing.stdout)
        self.assertIn("READY TO RESUME [billing-retry]: claude --resume sess-abc-123", ing.stdout)

        # 6. Verify ready, unapplied, search, amend, and applied
        ready = self.run_qbox("ready")
        self.assertIn("claude --resume sess-abc-123", ready.stdout)

        srch = self.run_qbox("search", "billing", "tenant")
        self.assertIn("Q0001 [UNAPPLIED] [CORE]", srch.stdout)
        self.assertIn("configurable per tenant", srch.stdout)

        self.assertEqual(self.run_qbox("applied", "Q0001").returncode, 0)
        unapp = self.run_qbox("unapplied", "--json")
        rows = json.loads(unapp.stdout)
        self.assertEqual([r["qid"] for r in rows], ["Q0002"])

        # Amending a settled answer flips it back to unapplied and preserves history
        amd = self.run_qbox("answer", "Q0001", "B", "--note", "Changed mind after ops review", "--amend")
        self.assertEqual(amd.returncode, 0, amd.stderr)
        settled_doc = json.loads(self.settled.read_text(encoding="utf-8"))
        self.assertTrue(settled_doc["answers"]["Q0001"]["unapplied"])
        self.assertEqual(len(settled_doc["answers"]["Q0001"]["history"]), 1)

    def test_withdraw_is_soft_and_reversible(self):
        self.run_qbox("ask", "--title", "Temp q", "--context", "ctx", "--option", "One", "--option", "Two")
        # Withdraw requires non-empty reason
        self.assertNotEqual(self.run_qbox("withdraw", "Q0001", "--reason", "  ").returncode, 0)
        wd = self.run_qbox("withdraw", "Q0001", "--reason", "Superseded by Q0002")
        self.assertEqual(wd.returncode, 0, wd.stderr)
        self.assertIn("(no open questions)", self.run_qbox("open").stdout)
        # Reopen puts it right back
        ro = self.run_qbox("reopen", "Q0001")
        self.assertEqual(ro.returncode, 0, ro.stderr)
        self.assertIn("Q0001 [open]", self.run_qbox("open").stdout)


if __name__ == "__main__":
    unittest.main()

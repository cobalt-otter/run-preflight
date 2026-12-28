"""Tests for escaped Markdown receipts and unchanged gating semantics."""

import subprocess
import sys
import unittest
from pathlib import Path

from run_preflight import CHECKS, VERSION, render_markdown

ROOT = Path(__file__).resolve().parents[1]


def minimal_receipt(unmet=()):
    return {
        "checks": {
            key: {"status": "verified", "source": "test", "detail": "ok", "suggestion": ""}
            for key in CHECKS
        },
        "required": sorted(unmet), "unmet": list(unmet),
        "requested": {"model": None, "effort": None},
    }


class MarkdownV11Tests(unittest.TestCase):
    def test_markdown_escapes_pipes_backticks_html_and_newlines(self):
        receipt = minimal_receipt()
        receipt["checks"]["model"] = {
            "status": "blocked", "source": "a|b", "detail": "bad <script>\nnext `tick` \\| end",
            "suggestion": "", "observed": "x|y\nz<script>",
        }
        receipt["requested"]["model"] = "m|`x`"
        text = render_markdown(receipt)
        self.assertNotIn("<script>", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("bad &lt;script&gt; next", text)
        self.assertNotIn("bad <script>\nnext", text)
        rows = [line for line in text.splitlines() if line.startswith("| ")]
        self.assertEqual(len(rows), 2 + len(CHECKS))  # header, separator, 16 checks

    def test_cli_markdown_exit_codes_follow_require_not_format(self):
        report_only = subprocess.run(
            [sys.executable, "-B", str(ROOT / "run_preflight.py"), "--format", "markdown"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(report_only.returncode, 0, report_only.stderr)
        self.assertIn("REPORT ONLY", report_only.stdout)
        self.assertIn(VERSION, report_only.stdout)

        gated = subprocess.run(
            [sys.executable, "-B", str(ROOT / "run_preflight.py"), "--format", "markdown",
             "--require", "model"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(gated.returncode, 1, gated.stderr)
        self.assertIn("Required gate: **UNMET", gated.stdout)
        self.assertIn("model", gated.stdout)

    def test_cli_markdown_with_synthetic_observations_can_pass(self):
        run = subprocess.run(
            [sys.executable, "-B", str(ROOT / "run_preflight.py"),
             "--observations", "examples/demo.json", "--run-id", "demo-01",
             "--github-repo", "example/demo", "--model", "demo-model", "--effort", "high",
             "--require", "model", "--format", "markdown"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Required gate: **PASS**", run.stdout)


if __name__ == "__main__":
    unittest.main()

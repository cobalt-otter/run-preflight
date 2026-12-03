"""Exercise the exact downloadable launcher and bundle built from the checkout."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_two_builds_match_and_extracted_launcher_uses_bundled_example(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bins = []
            for name in ("first", "second"):
                out = root / name
                subprocess.run([sys.executable, "-B", str(ROOT / "tools" / "build_release.py"),
                                "--out", str(out)], check=True, capture_output=True, timeout=10)
                bins.append(out)
            sums = (bins[0] / "SHA256SUMS").read_text(encoding="ascii")
            for line in sums.splitlines():
                checksum, name = line.split("  ")
                data = (bins[0] / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), checksum)
                self.assertEqual(data, (bins[1] / name).read_bytes())
            self.assertEqual(sums, (bins[1] / "SHA256SUMS").read_text(encoding="ascii"))
            with zipfile.ZipFile(bins[0] / "run-preflight-1.0.0.zip") as bundle:
                self.assertIsNone(bundle.testzip())
                for name in bundle.namelist():
                    expected = (bins[0] if name.endswith(".pyz") else ROOT) / name
                    self.assertEqual(bundle.read(name), expected.read_bytes())
                bundle.extractall(root / "unpacked")
            sample = subprocess.run(
                [sys.executable, "run-preflight.pyz", "--observations", "examples/demo.json",
                 "--run-id", "demo-01", "--github-repo", "example/demo", "--model", "demo-model",
                 "--effort", "high", "--require", "model", "--format", "json"],
                cwd=root / "unpacked", check=True, capture_output=True, timeout=10)
            records = json.loads(sample.stdout)["checks"]
            self.assertEqual(records["model"]["status"], "verified")
            self.assertEqual(records["effort"]["status"], "unknown")
            self.assertEqual(records["goal"]["status"], "blocked")

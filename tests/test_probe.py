import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from probe import inspect_local


def fixture_git(target, *args):
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")
           if k in os.environ}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    subprocess.run(["git", "-C", str(target), *args], env=env, check=True, timeout=10)


class GitProbeTests(unittest.TestCase):
    def test_output_key_presence_is_not_remote_access(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            fixture_git(target, "init", "--template=", "-q")
            fixture_git(target, "config", "remote.origin.url", "https://fixture.invalid/demo.git")
            checks = inspect_local(target, None)
            self.assertEqual(checks["git_remote"]["status"], "verified")
            self.assertNotIn("fixture.invalid", str(checks))
            self.assertEqual(checks["git_status"]["status"], "verified")
            self.assertIn("clean", checks["git_status"]["detail"].lower())
            self.assertEqual(checks["write_capability"]["status"], "unknown")

    def test_local_filter_configuration_limits_status(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            fixture_git(target, "init", "--template=", "-q")
            fixture_git(target, "config", "filter.demo.clean", "unused-fixture-helper")
            self.assertEqual(inspect_local(target, None)["git_status"]["status"], "unknown")

    def test_missing_path_does_not_block_process_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            checks = inspect_local(Path(directory) / "missing", None)
            self.assertEqual(checks["path"]["status"], "blocked")
            self.assertEqual(checks["process"]["status"], "verified")
            self.assertNotEqual(checks["read_capability"]["status"], "verified")

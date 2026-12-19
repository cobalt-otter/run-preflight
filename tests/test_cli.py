"""Black-box acceptance tests for the public RunPreflight CLI."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "run_preflight.py"
GIT = shutil.which("git")
CHECK_NAMES = {
    "process",
    "network",
    "cwd",
    "path",
    "read_capability",
    "write_capability",
    "git_repo",
    "git_status",
    "git_remote",
    "remote_visibility",
    "model",
    "effort",
    "goal",
    "connector_account",
    "connector_repository",
    "local_push_auth",
}

NETWORK_AUDIT = """\
import os
from pathlib import Path
import shlex
import sys


def guard(event, args):
    network_call = event in {
        "socket.__new__",
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
    }
    forbidden_command = False
    if event == "subprocess.Popen":
        arguments = args[1]
        if isinstance(arguments, str):
            arguments = [part.strip('"') for part in shlex.split(arguments, posix=False)]
        executable = Path(os.fsdecode(args[0] or arguments[0])).stem.lower()
        forbidden_command = executable in {"gh", "ssh", "curl", "codex"}
        if executable == "git":
            forbidden_command = bool(
                {"credential", "fetch", "ls-remote", "push"}.intersection(arguments)
            )
    if network_call or forbidden_command:
        Path(os.environ["RUN_PREFLIGHT_AUDIT_MARKER"]).write_text(event, encoding="utf-8")
        raise RuntimeError("Acceptance fixture blocks network and credential activity")


sys.addaudithook(guard)
"""


def fingerprint_tree(root):
    """Snapshot the synthetic project, including index metadata and lock side effects."""
    entries = {}
    for path in [root, *root.rglob("*")]:
        info = path.stat()
        contents = hashlib.sha256(path.read_bytes()).digest() if path.is_file() else None
        entries[path.relative_to(root).as_posix()] = (
            info.st_mode,
            info.st_mtime_ns,
            contents,
        )
    return entries


class PreflightAcceptanceTests(unittest.TestCase):
    def setUp(self):
        if GIT is None:
            self.skipTest("Git is required to create the synthetic fixtures")
        temp = tempfile.TemporaryDirectory(prefix="run-preflight-")
        self.addCleanup(temp.cleanup)
        self.fixture = Path(temp.name).resolve()
        self.repo = self.fixture / "demo project"
        self.repo.mkdir()

        empty_git_config = self.fixture / "empty.gitconfig"
        empty_git_config.touch()
        self.env = {
            key: os.environ[key]
            for key in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC")
            if key in os.environ
        }
        self.env.update(
            {
                "GIT_CONFIG_GLOBAL": str(empty_git_config),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ALLOW_PROTOCOL": "",
                "GIT_CEILING_DIRECTORIES": str(self.fixture),
                "PYTHONIOENCODING": "utf-8",
            }
        )
        self.git("init", "--quiet", "--template=")

    def git(self, *args):
        result = subprocess.run(
            [GIT, *args],
            cwd=self.repo,
            env=self.env,
            timeout=12,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def cli(self, *args, cwd=None, code=0):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=self.repo if cwd is None else cwd,
            env=self.env,
            timeout=12,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def checks(self, *args, cwd=None, code=0):
        result = self.cli("--format", "json", *args, cwd=cwd, code=code)
        checks = json.loads(result.stdout)["checks"]
        self.assertTrue(CHECK_NAMES <= checks.keys())
        for name in CHECK_NAMES:
            with self.subTest(check=name):
                record = checks[name]
                self.assertIn(record["status"], {"verified", "blocked", "unknown"})
                for field in ("source", "detail", "suggestion"):
                    self.assertIsInstance(record[field], str)
                if record["status"] != "verified":
                    self.assertTrue(record["suggestion"].strip())
        return checks

    def assert_statuses(self, checks, **expectations):
        for status, names in expectations.items():
            for name in names:
                with self.subTest(check=name):
                    self.assertEqual(checks[name]["status"], status, checks[name])

    def observation(self, record):
        path = self.fixture / "observations.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        return path

    def commit_fixture(self, path):
        path.write_text("sample\n", encoding="utf-8")
        self.git("add", "--", path.name)
        self.commit()

    def commit(self):
        self.git(
            "-c",
            "user.name=RunPreflight Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgSign=false",
            # Detached maintenance can mutate .git while fingerprint_tree reads it.
            "-c",
            "maintenance.auto=false",
            "commit",
            "--quiet",
            "-m",
            "Synthetic fixture",
        )

    def test_empty_path_arguments_do_not_verify_the_current_directory(self):
        for option in ("--target", "--expect-cwd", "--observations"):
            with self.subTest(option=option):
                result = self.cli(option, "", "--require", "path", "--require", "cwd", code=2)
                self.assertEqual(result.stdout, "")
                self.assertIn("empty path", result.stderr)
                self.assertNotIn(str(self.repo), result.stderr)
        self.assert_statuses(self.checks(), verified=("path", "cwd"))
        self.assert_statuses(self.checks("--target", ".", "--expect-cwd", "."), verified=("path", "cwd"))

    def test_offline_empty_repository_receipt_with_no_credentials(self):
        audit_dir = self.fixture / "audit"
        audit_dir.mkdir()
        (audit_dir / "sitecustomize.py").write_text(NETWORK_AUDIT, encoding="utf-8")
        audit_marker = self.fixture / "unexpected-network-or-credential-call"
        self.env["PYTHONPATH"] = str(audit_dir)
        self.env["RUN_PREFLIGHT_AUDIT_MARKER"] = str(audit_marker)
        self.git("config", "--local", "remote.origin.url", "https://example.invalid/demo/project")

        args = (
            "--expect-cwd",
            str(self.repo),
            "--model",
            "demo-model",
            "--effort",
            "xhigh",
            "--github-repo",
            "demo/project",
            "--require",
            "git_repo",
        )
        self.cli("--help")
        checks = self.checks(*args)
        self.assert_statuses(
            checks,
            verified=("process", "cwd", "path", "read_capability", "git_repo", "git_status", "git_remote"),
            unknown=(
                "network",
                "write_capability",
                "model",
                "effort",
                "goal",
                "remote_visibility",
                "connector_account",
                "connector_repository",
                "local_push_auth",
            ),
        )
        self.assertIn("clean", checks["git_status"]["detail"].lower())
        self.assertEqual(
            self.cli("--format", "json", *args).stdout,
            self.cli("--format", "json", *args).stdout,
        )
        self.assertFalse(audit_marker.exists())

    def test_wrong_process_directory_does_not_relabel_the_target(self):
        checks = self.checks(
            "--target",
            str(self.repo),
            "--expect-cwd",
            str(self.repo),
            "--require",
            "cwd",
            cwd=self.fixture,
            code=1,
        )
        self.assert_statuses(checks, blocked=("cwd",), verified=("path", "git_repo"))

    def test_missing_target_keeps_git_and_capabilities_unverified(self):
        checks = self.checks("--target", str(self.fixture / "missing"))
        self.assert_statuses(checks, verified=("process",), blocked=("path",))
        for name in ("read_capability", "write_capability", "git_repo", "git_status", "git_remote"):
            with self.subTest(check=name):
                self.assertNotEqual(checks[name]["status"], "verified")

    def test_no_git_executable_keeps_local_path_data_available(self):
        empty_bin = self.fixture / "empty-bin"
        empty_bin.mkdir()
        self.env["PATH"] = str(empty_bin)
        checks = self.checks()
        self.assert_statuses(checks, verified=("process", "path", "read_capability"))
        for name in ("git_repo", "git_status", "git_remote"):
            with self.subTest(check=name):
                self.assertNotEqual(checks[name]["status"], "verified")

    def test_paths_are_disclosed_only_when_requested(self):
        checks = self.checks("--expect-cwd", str(self.repo))
        for name in ("cwd", "path"):
            self.assertNotIn("observed", checks[name])

        checks = self.checks("--expect-cwd", str(self.repo), "--show-paths")
        for name in ("cwd", "path"):
            self.assertTrue(os.path.samefile(self.repo, checks[name]["observed"]))

    def test_missing_expected_cwd_preserves_observed_path_only_on_request(self):
        args = ("--expect-cwd", str(self.fixture / "missing"), "--require", "cwd")
        hidden = self.checks(*args, code=1)["cwd"]
        self.assertEqual(hidden["status"], "blocked")
        self.assertNotIn("observed", hidden)

        shown = self.checks(*args, "--show-paths", code=1)["cwd"]
        self.assertEqual(shown["status"], "blocked")
        self.assertIn("observed", shown)
        self.assertTrue(os.path.samefile(self.repo, shown["observed"]))

    def test_bare_metadata_cannot_verify_a_worktree(self):
        target = self.fixture / "bare layout"
        target.mkdir()
        self.git("init", "--bare", "--quiet", str(target / ".git"))
        checks = self.checks("--target", str(target))
        self.assert_statuses(checks, verified=("path", "read_capability"))
        for name in ("git_repo", "git_status"):
            with self.subTest(check=name):
                self.assertNotEqual(checks[name]["status"], "verified")

    def test_defaults_and_git_configuration_cannot_verify_model_or_auth(self):
        marker = "synthetic-fake-value-do-not-print"
        self.env["GH_TOKEN"] = marker
        self.env["OPENAI_API_KEY"] = marker
        self.env["CODEX_MODEL"] = "demo-model"
        self.env["CODEX_REASONING_EFFORT"] = "high"
        self.git(
            "config",
            "--local",
            "remote.origin.url",
            f"https://fixture:{marker}@example.invalid/demo/project",
        )
        self.git(
            "config",
            "--local",
            "credential.helper",
            "!echo unexpected > acceptance-credential-helper-ran",
        )
        before = fingerprint_tree(self.repo)
        result = self.cli(
            "--format",
            "json",
            "--model",
            "demo-model",
            "--effort",
            "high",
            "--github-repo",
            "demo/project",
            "--require",
            "local_push_auth",
            code=1,
        )

        self.assertNotIn(marker, result.stdout + result.stderr)
        checks = json.loads(result.stdout)["checks"]
        self.assert_statuses(
            checks,
            verified=("git_remote",),
            unknown=("model", "effort", "goal", "remote_visibility", "local_push_auth"),
        )
        self.assertEqual(before, fingerprint_tree(self.repo))

    def test_tracked_status_includes_index_and_never_updates_it(self):
        tracked = self.repo / "synthetic-private-filename.txt"
        self.commit_fixture(tracked)
        (self.repo / "untracked-private-filename.txt").write_text("fixture\n", encoding="utf-8")
        timestamp = tracked.stat().st_mtime_ns - 2_000_000_000
        os.utime(tracked, ns=(timestamp, timestamp))
        before = fingerprint_tree(self.repo)
        clean = self.checks()["git_status"]
        self.assertEqual("verified", clean["status"])
        self.assertIn("clean", clean["detail"].lower())
        self.assertEqual(before, fingerprint_tree(self.repo))

        tracked.write_text("A changed tracked file.\n", encoding="utf-8")
        before = fingerprint_tree(self.repo)
        unstaged = self.cli("--format", "json")
        unstaged_status = json.loads(unstaged.stdout)["checks"]["git_status"]
        self.assertEqual("verified", unstaged_status["status"])
        self.assertNotEqual(clean["detail"], unstaged_status["detail"])
        self.assertNotIn(tracked.name, unstaged.stdout + unstaged.stderr)
        self.assertNotIn("untracked-private-filename.txt", unstaged.stdout + unstaged.stderr)
        self.assertEqual(before, fingerprint_tree(self.repo))

        self.git("add", "--", tracked.name)
        before = fingerprint_tree(self.repo)
        staged = self.checks()["git_status"]
        self.assertEqual("verified", staged["status"])
        self.assertNotEqual(clean["detail"], staged["detail"])
        self.assertEqual(before, fingerprint_tree(self.repo))

    def test_staged_gitlink_change_cannot_report_a_clean_index(self):
        self.commit_fixture(self.repo / "sample.txt")
        old_oid = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{old_oid},module")
        self.commit()
        new_oid = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{new_oid},module")
        before = fingerprint_tree(self.repo)

        status = self.checks()["git_status"]
        self.assertEqual(before, fingerprint_tree(self.repo))
        self.assertIn(status["status"], {"unknown", "verified"})
        if status["status"] == "verified":
            self.assertIn("dirty", status["detail"].lower())

    def test_configured_filter_cannot_run_during_status(self):
        tracked = self.repo / "sample.txt"
        self.commit_fixture(tracked)
        (self.repo / ".gitattributes").write_text("sample.txt filter=fixture\n", encoding="utf-8")
        self.git("config", "--local", "filter.fixture.clean", "cat > acceptance-filter-ran")
        tracked.write_text("other!\n", encoding="utf-8")
        timestamp = tracked.stat().st_mtime_ns - 2_000_000_000
        os.utime(tracked, ns=(timestamp, timestamp))
        before = fingerprint_tree(self.repo)
        checks = self.checks()
        self.assert_statuses(checks, verified=("git_repo",), unknown=("git_status",))
        self.assertEqual(before, fingerprint_tree(self.repo))

    def test_split_index_keeps_its_shared_index_untouched(self):
        self.commit_fixture(self.repo / "sample.txt")
        self.git("update-index", "--split-index")
        shared_indexes = list((self.repo / ".git").glob("sharedindex.*"))
        self.assertTrue(shared_indexes)
        for shared in shared_indexes:
            timestamp = shared.stat().st_mtime_ns - 10_000_000_000
            os.utime(shared, ns=(timestamp, timestamp))

        before = fingerprint_tree(self.repo)
        checks = self.checks()
        self.assertEqual("verified", checks["git_repo"]["status"])
        self.assertEqual(before, fingerprint_tree(self.repo))

    def test_supplied_scope_can_verify_evidence_without_claiming_push_access(self):
        record = self.observation(
            {
                "schema_version": 1,
                "run_id": "run-fixture",
                "codex": {
                    "runtime": {
                        "source": "codex_run_metadata",
                        "model": "demo-model",
                        "effort": "high",
                    },
                    "goal": {"available": False},
                },
                "github": {
                    "repository": "demo/project",
                    "visibility": "private",
                    "connector_account": {"result": "observed", "login": "sample-operator"},
                    "connector_repository": "readable",
                    "local_push_auth": "missing_credentials",
                },
            }
        )
        args = (
            "--observations",
            str(record),
            "--run-id",
            "run-fixture",
            "--github-repo",
            "DEMO/PROJECT",
            "--model",
            "demo-model",
            "--effort",
            "high",
        )
        checks = self.checks(*args, "--require", "remote_visibility")
        self.assert_statuses(
            checks,
            verified=(
                "model",
                "effort",
                "remote_visibility",
                "connector_account",
                "connector_repository",
            ),
            blocked=("goal", "local_push_auth"),
            unknown=("write_capability",),
        )
        self.assertNotEqual(checks["git_remote"]["status"], "verified")
        self.checks(*args, "--require", "connector_account", "--require", "local_push_auth", code=1)

    def test_out_of_scope_observations_cannot_verify_runtime_or_repository(self):
        record = self.observation(
            {
                "schema_version": 1,
                "run_id": "run-fixture",
                "codex": {
                    "runtime": {"source": "codex_app_server", "model": "demo-model"},
                    "goal": {"created": True, "read_back": True},
                },
                "github": {
                    "repository": "demo/project",
                    "visibility": "public",
                    "connector_account": {"result": "observed", "login": "sample-operator"},
                    "connector_repository": "readable",
                    "local_push_auth": "authenticated",
                },
            }
        )
        for scope in (
            (),
            ("--run-id", "different-run", "--github-repo", "demo/project"),
        ):
            checks = self.checks("--observations", str(record), *scope)
            self.assert_statuses(
                checks,
                unknown=(
                    "model",
                    "goal",
                    "remote_visibility",
                    "connector_account",
                    "connector_repository",
                    "local_push_auth",
                ),
            )

        checks = self.checks(
            "--observations",
            str(record),
            "--run-id",
            "run-fixture",
            "--github-repo",
            "sample/other-project",
            "--model",
            "other-model",
        )
        self.assert_statuses(
            checks,
            verified=("goal",),
            blocked=("model",),
            unknown=("remote_visibility", "connector_account", "connector_repository", "local_push_auth"),
        )

        checks = self.checks(
            "--observations",
            str(record),
            "--run-id",
            "run-fixture",
            "--github-repo",
            "demo/project",
            "--model",
            "demo-model",
        )
        self.assert_statuses(checks, verified=("model", "goal"), unknown=("local_push_auth", "effort"))

    def test_app_server_goal_readback_is_bound_to_thread(self):
        record = self.observation(
            {
                "schema_version": 1,
                "run_id": "run-fixture",
                "app_server_goal": {"threadId": "run-fixture", "status": "active"},
            }
        )
        checks = self.checks("--observations", str(record), "--run-id", "run-fixture")
        self.assert_statuses(checks, verified=("goal",), unknown=("model", "effort"))
        checks = self.checks("--observations", str(record), "--run-id", "other-run")
        self.assertEqual("unknown", checks["goal"]["status"])

    def test_malformed_and_over_limit_observations_are_safe_input_errors(self):
        marker = "synthetic-extra-field-value"
        path = self.fixture / "observations.json"
        valid = json.dumps({"schema_version": 1, "run_id": "run-fixture"})
        at_limit = valid.ljust(32 * 1024)
        path.write_text(at_limit, encoding="utf-8")
        self.checks("--observations", str(path))
        cases = {
            "syntax": "{",
            "duplicate": '{"schema_version":1,"run_id":"run-fixture","run_id":"other"}',
            "version": '{"schema_version":999,"run_id":"run-fixture"}',
            "boolean": (
                '{"schema_version":1,"run_id":"run-fixture",'
                '"codex":{"goal":{"created":"true","read_back":true}}}'
            ),
            "unexpected key": json.dumps(
                {"schema_version": 1, "run_id": "run-fixture", "raw_result": marker}
            ),
            "size": at_limit + " ",
        }
        for case, contents in cases.items():
            with self.subTest(case=case):
                path.write_text(contents, encoding="utf-8")
                result = self.cli("--observations", str(path), code=2)
                self.assertTrue(result.stderr.strip())
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn(marker, result.stdout + result.stderr)

    def test_text_entry_point_and_bad_require_argument(self):
        result = self.cli("--expect-cwd", str(self.repo))
        self.assertIn("cwd", result.stdout.lower())
        self.assertIn("verified", result.stdout.lower())
        result = self.cli("--require", "nosuchcheck", code=2)
        self.assertTrue(result.stderr.strip())
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

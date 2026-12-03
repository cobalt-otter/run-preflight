"""Test the scoped observations evaluator with synthetic local input."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from observations import evaluate


CHECKS = {
    "model",
    "effort",
    "goal",
    "connector_account",
    "connector_repository",
    "remote_visibility",
    "local_push_auth",
}


class ObservationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "observations.json"

    def write(self, **sections):
        document = {"schema_version": 1, "run_id": "sample-run", **sections}
        self.path.write_text(json.dumps(document), encoding="utf-8")
        return self.path

    def evaluate(self, *, run_id="sample-run", repo="example/demo", model="demo-model", effort="high"):
        return evaluate(self.path, run_id, repo, model, effort)

    def test_missing_observations_keep_all_checks_unknown(self):
        result = evaluate(None, "sample-run", "example/demo", "demo-model", "high")
        self.assertEqual(set(result), CHECKS)
        for check in result.values():
            self.assertEqual(check["status"], "unknown")
            self.assertTrue(check["suggestion"])

    def test_scoped_observations_are_reported_with_their_sources(self):
        self.write(
            codex={
                "runtime": {"source": "codex_app_server", "model": "demo-model", "effort": "high"},
                "goal": {"created": True, "read_back": True},
            },
            github={
                "repository": "Example/Demo",
                "connector_account": {"result": "observed", "login": "synthetic-user"},
                "connector_repository": "readable",
                "visibility": "private",
                "local_push_auth": "authenticated",
            },
        )
        result = self.evaluate()
        self.assertEqual(set(result), CHECKS)
        for name in CHECKS - {"local_push_auth"}:
            with self.subTest(name=name):
                self.assertEqual(result[name]["status"], "verified")
                self.assertTrue(result[name]["source"].startswith("supplied_"))
        self.assertEqual(result["model"]["observed"], "demo-model")
        self.assertEqual(result["effort"]["observed"], "high")
        self.assertEqual(result["connector_account"]["observed"], "synthetic-user")
        self.assertEqual(result["remote_visibility"]["observed"], "private")
        self.assertEqual(result["local_push_auth"]["status"], "unknown")
        self.assertEqual(result, self.evaluate())

    def test_request_mismatch_and_partial_metadata_are_distinct(self):
        self.write(codex={"runtime": {"source": "codex_run_metadata", "model": "other-model"}})
        result = self.evaluate()
        self.assertEqual(result["model"]["status"], "blocked")
        self.assertEqual(result["model"]["observed"], "other-model")
        self.assertEqual(result["effort"]["status"], "unknown")
        self.assertEqual(self.evaluate(model=None)["model"]["status"], "verified")

    def test_runtime_without_model_can_verify_only_effort(self):
        self.write(codex={"runtime": {"source": "codex_doctor", "effort": "max"}})
        result = self.evaluate(effort="max")
        self.assertEqual(result["model"]["status"], "unknown")
        self.assertEqual(result["effort"]["status"], "verified")
        self.assertEqual(self.evaluate(effort="xhigh")["effort"]["status"], "blocked")

    def test_unavailable_goal_with_no_local_credentials(self):
        self.write(
            codex={"goal": {"available": False}},
            github={
                "repository": "example/demo",
                "connector_repository": "readable",
                "local_push_auth": "missing_credentials",
            },
        )
        result = self.evaluate()
        self.assertEqual(result["goal"]["status"], "blocked")
        self.assertEqual(result["connector_account"]["status"], "unknown")
        self.assertEqual(result["connector_repository"]["status"], "verified")
        self.assertEqual(result["local_push_auth"]["status"], "blocked")

    def test_goal_creation_alone_is_unknown(self):
        self.write(codex={"goal": {"created": True, "read_back": False}})
        self.assertEqual(self.evaluate()["goal"]["status"], "unknown")

    def test_app_server_goal_readback_matches_same_thread(self):
        self.write(app_server_goal={"threadId": "sample-run", "status": "active"})
        result = self.evaluate()["goal"]
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["source"], "supplied_codex_app_server_goal")
        self.assertEqual(result["observed"], "active")
        self.assertEqual(self.evaluate(run_id=None)["goal"]["status"], "unknown")

    def test_app_server_goal_wrong_thread_is_unknown_without_affecting_runtime(self):
        self.write(
            app_server_goal={"threadId": "different-run", "status": "active"},
            codex={"runtime": {"source": "codex_run_metadata", "model": "demo-model"}},
        )
        result = self.evaluate()
        self.assertEqual(result["goal"]["status"], "unknown")
        self.assertEqual(result["model"]["status"], "verified")

    def test_app_server_goal_forbids_double_evidence_and_raw_fields(self):
        for projection in (
            {"threadId": "sample-run", "status": "active", "objective": "synthetic-sensitive-value"},
            {"threadId": "sample-run", "status": "paused"},
            {"threadId": "sample-run", "status": 1},
        ):
            self.write(app_server_goal=projection)
            with self.assertRaises(ValueError) as error:
                self.evaluate()
            self.assertNotIn("synthetic-sensitive-value", str(error.exception))
        self.write(
            app_server_goal={"threadId": "sample-run", "status": "active"},
            codex={"goal": {"available": False}},
        )
        with self.assertRaisesRegex(ValueError, "one Goal"):
            self.evaluate()

    def test_wrong_or_unspecified_run_prevents_all_verification(self):
        self.write(
            codex={"goal": {"created": True, "read_back": True}},
            github={"repository": "example/demo", "connector_repository": "readable"},
        )
        for run_id in ("another-run", None):
            with self.subTest(run_id=run_id):
                self.assertEqual(
                    {check["status"] for check in self.evaluate(run_id=run_id).values()},
                    {"unknown"},
                )

    def test_wrong_or_unspecified_repo_only_prevents_github_verification(self):
        self.write(
            codex={"goal": {"created": True, "read_back": True}},
            github={
                "repository": "other/demo",
                "connector_account": {"result": "observed", "login": "synthetic-user"},
                "connector_repository": "readable",
                "visibility": "public",
                "local_push_auth": "denied",
            },
        )
        for repo in ("example/demo", None):
            with self.subTest(repo=repo):
                result = self.evaluate(repo=repo)
                self.assertEqual(result["goal"]["status"], "verified")
                for name in ("connector_account", "connector_repository", "remote_visibility", "local_push_auth"):
                    self.assertEqual(result[name]["status"], "unknown")

    def test_account_and_repo_access_can_disagree(self):
        self.write(
            github={
                "repository": "example/demo",
                "connector_account": {"result": "observed", "login": "synthetic-user"},
                "connector_repository": "not_found",
            },
        )
        result = self.evaluate()
        self.assertEqual(result["connector_account"]["status"], "verified")
        self.assertEqual(result["connector_repository"]["status"], "blocked")
        self.assertEqual(result["remote_visibility"]["status"], "unknown")
        self.assertEqual(result["local_push_auth"]["status"], "unknown")

    def test_visibility_metadata_does_not_verify_connector_access(self):
        self.write(github={"repository": "example/demo", "visibility": "internal"})
        result = self.evaluate()
        self.assertEqual(result["remote_visibility"]["status"], "verified")
        self.assertEqual(result["remote_visibility"]["observed"], "internal")
        self.assertEqual(result["connector_repository"]["status"], "unknown")

    def test_explicit_connector_denial_is_separate_from_local_auth(self):
        self.write(
            github={
                "repository": "example/demo",
                "connector_account": {"result": "unavailable"},
                "connector_repository": "denied",
            },
        )
        result = self.evaluate()
        self.assertEqual(result["connector_account"]["status"], "blocked")
        self.assertEqual(result["connector_repository"]["status"], "blocked")
        self.assertEqual(result["local_push_auth"]["status"], "unknown")

    def test_invalid_fields_and_enums_are_rejected_without_echo(self):
        cases = (
            {"raw": "synthetic-sensitive-value"},
            {"codex": {"runtime": {"source": "synthetic-sensitive-value", "model": "demo-model"}}},
            {"codex": {"runtime": {"source": "codex_app_server", "model": "../../synthetic-sensitive-value"}}},
            {"codex": {"runtime": {"source": "codex_app_server", "effort": ["synthetic-sensitive-value"]}}},
            {"codex": {"runtime": {"source": "codex_app_server"}}},
            {"codex": {"goal": {"created": 1, "read_back": True}}},
            {"codex": {"goal": {"available": True}}},
            {"github": {"repository": "example/demo", "connector_account": {"result": "denied", "login": "synthetic-sensitive-value"}}},
            {"github": {"repository": "example/../synthetic-sensitive-value", "connector_repository": "readable"}},
            {"github": {"repository": "example/demo", "local_push_auth": "synthetic-sensitive-value"}},
            {"github": {"repository": "example/demo", "visibility": "synthetic-sensitive-value"}},
        )
        for index, sections in enumerate(cases):
            with self.subTest(index=index):
                self.write(**sections)
                with self.assertRaises(ValueError) as error:
                    self.evaluate()
                self.assertNotIn("synthetic-sensitive-value", str(error.exception))

    def test_wrong_version_and_null_objects_are_rejected(self):
        for version in (True, 2, 1.0, "1", None):
            with self.subTest(version=version):
                self.write(schema_version=version)
                with self.assertRaises(ValueError):
                    self.evaluate()
        self.write(codex=None)
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_duplicate_key_at_any_level_is_rejected(self):
        self.path.write_text(
            '{"schema_version":1,"run_id":"sample-run","codex":{"goal":'
            '{"available":false,"available":false}}}',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "[Dd]uplicate"):
            self.evaluate()

    def test_boundary_size_and_bad_encodings(self):
        self.write()
        valid = self.path.read_bytes()
        self.path.write_bytes(valid.ljust(32 * 1024, b" "))
        self.assertEqual(self.evaluate()["model"]["status"], "unknown")
        self.path.write_bytes(valid.ljust(32 * 1024 + 1, b" "))
        with self.assertRaisesRegex(ValueError, "32 KiB"):
            self.evaluate()
        for data in (b"\xff", b"[", b'{"schema_version":1,"run_id":NaN}', b"[" * 4000 + b"]" * 4000):
            with self.subTest(size=len(data)):
                self.path.write_bytes(data)
                with self.assertRaises(ValueError):
                    self.evaluate()

    def test_missing_path_and_directory_are_clean_errors(self):
        for path in (self.path, self.path.parent, str(self.path) + "\0"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError) as error:
                    evaluate(path, "sample-run", None, None, None)
                self.assertNotIn(str(self.path.parent), str(error.exception))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "This OS has no mkfifo")
    def test_fifo_is_rejected_without_waiting_for_a_writer(self):
        os.mkfifo(self.path)
        command = [
            sys.executable,
            "-B",
            "-c",
            "import sys; from importlib import import_module\n"
            "evaluate = import_module(sys.argv[2]).evaluate\n"
            "try:\n evaluate(sys.argv[1], 'sample-run', None, None, None)\n"
            "except ValueError:\n sys.exit(0)\n"
            "sys.exit(1)\n",
            str(self.path),
            evaluate.__module__,
        ]
        result = subprocess.run(command, capture_output=True, timeout=3, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))

    @unittest.skipUnless(hasattr(os, "symlink"), "This OS has no symlink")
    def test_symlink_is_rejected(self):
        self.write()
        link = self.path.with_name("link.json")
        try:
            link.symlink_to(self.path)
        except (NotImplementedError, OSError):
            self.skipTest("Symlinks are unavailable to this user")
        with self.assertRaises(ValueError):
            evaluate(link, "sample-run", None, None, None)


if __name__ == "__main__":
    unittest.main()

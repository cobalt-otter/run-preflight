"""Time seven complete CLI processes against a small, synthetic clean Git checkout."""
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    git = shutil.which("git")
    if git is None:
        raise SystemExit("Git 2.39+ is required for this benchmark.")
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")
           if k in os.environ}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="",
               GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def fixture_git(*args):
            subprocess.run([git, *args], cwd=root, env=env, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)

        fixture_git("init", "--template=", "--quiet")
        for index in range(10):
            (root / ("note-%02d.txt" % index)).write_text("synthetic note\n", encoding="utf-8")
        fixture_git("add", "--", ".")
        fixture_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgSign=false", "commit", "-qm", "Synthetic fixture")
        cmd = [sys.executable, str(ROOT / "run_preflight.py"), "--format", "json",
               "--require", "git_status"]
        times = []
        previous = None
        for _ in range(7):
            start = time.perf_counter()
            result = subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True, timeout=20)
            times.append((time.perf_counter() - start) * 1000)
            if previous is not None and previous != result.stdout:
                raise SystemExit("Receipt changed across identical runs.")
            previous = result.stdout
        if "clean" not in json.loads(previous)["checks"]["git_status"]["detail"]:
            raise SystemExit("Expected a clean tracked fixture.")
    print("7 complete CLI processes, 10 clean tracked files, identical JSON.")
    print("%s %s, Python %s" % (platform.system(), platform.machine(), platform.python_version()))
    print("Elapsed median %.1f ms, range %.1f to %.1f ms." %
          (statistics.median(times), min(times), max(times)))


if __name__ == "__main__":
    main()

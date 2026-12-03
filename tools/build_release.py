"""Build deterministic, dependency-free release files from this checkout."""
import argparse
import hashlib
import io
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "run-preflight.pyz"
BUNDLE_NAME = "run-preflight-1.0.0.zip"


def archive(contents):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as out:
        for name, data in sorted(contents.items()):
            item = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            out.writestr(item, data)
    return stream.getvalue()


def build(directory):
    app = archive({name: (ROOT / path).read_bytes() for name, path in
                   (("__main__.py", "run_preflight.py"), ("observations.py", "observations.py"),
                    ("probe.py", "probe.py"), ("LICENSE", "LICENSE"))})
    names = ("README.md", "README.zh-CN.md", "LICENSE", "NOTICE.md", "CHANGELOG.md",
             "quickstart.zh-CN.html", "examples/demo.json", "docs/observations.md")
    contents = {name: (ROOT / name).read_bytes() for name in names}
    payloads = {APP_NAME: app, BUNDLE_NAME: archive({**contents, APP_NAME: app})}
    sums = "".join(hashlib.sha256(data).hexdigest() + "  " + name + "\n"
                   for name, data in sorted(payloads.items()))
    directory.mkdir(parents=True, exist_ok=True)
    # Release builds may be repeated. Refuse to overwrite different local files.
    output = {**payloads, "SHA256SUMS": sums.encode("ascii")}
    for name, data in output.items():
        path = directory / name
        if path.is_symlink() or (path.exists() and path.read_bytes() != data):
            raise SystemExit("Output already contains a different file. Select a fresh directory.")
    for name, data in output.items():
        if not (directory / name).exists():
            with (directory / name).open("xb") as handle:
                handle.write(data)
    print(sums, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("dist"), help="output directory")
    build(parser.parse_args().out)

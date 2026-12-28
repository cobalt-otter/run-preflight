#!/usr/bin/env python3
"""Render a read-only preflight receipt for a local AI coding task."""
import sys

# Importing companion source files must not create __pycache__ in the checkout.
sys.dont_write_bytecode = True

import argparse
import json
import os
from pathlib import Path

from observations import EFFORTS, LABEL, REPOSITORY, evaluate
from probe import inspect_local

VERSION = "1.1.0"
CHECKS = ("process", "network", "cwd", "path", "read_capability", "write_capability",
          "git_repo", "git_status", "git_remote", "model", "effort", "goal",
          "remote_visibility", "connector_account", "connector_repository", "local_push_auth")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse sometimes embeds an entire invalid argument in its error message.
        self.print_usage(sys.stderr)
        self.exit(2, "run-preflight: invalid arguments. See --help for supported options.\n")


def arguments(argv):
    parser = Parser(prog="run-preflight", description=__doc__, allow_abbrev=False)

    def path_argument(value):
        # Path("") becomes ".", which could silently verify the wrong directory.
        if value == "":
            parser.exit(2, "run-preflight: empty path. Supply a file or directory, or use '.' for the current directory.\n")
        return Path(value)

    parser.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    parser.add_argument("--target", type=path_argument, default=Path("."),
                        help="directory to inspect (default: process working directory)")
    parser.add_argument("--expect-cwd", type=path_argument, help="expected process working directory")
    parser.add_argument("--show-paths", action="store_true", help="include resolved local paths in output")
    parser.add_argument("--model", help="requested model identifier")
    parser.add_argument("--effort", choices=EFFORTS, help="requested reasoning effort")
    parser.add_argument("--run-id", help="expected run identifier for supplied observations")
    parser.add_argument("--github-repo", metavar="OWNER/REPO", help="expected GitHub repository scope")
    parser.add_argument("--observations", type=path_argument, help="explicit redacted v1 JSON observation file")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    parser.add_argument("--require", choices=CHECKS, action="append", default=[], metavar="CHECK",
                        help="exit 1 unless this check is verified (repeatable): " + ", ".join(CHECKS))
    if len(argv) > 64 or any(len(arg) > 4096 for arg in argv):
        parser.error("argument limit")
    args = parser.parse_args(argv)
    for value in (args.model, args.run_id):
        if value is not None and not LABEL.fullmatch(value):
            parser.error("identifier")
    if args.github_repo is not None:
        if not REPOSITORY.fullmatch(args.github_repo) or args.github_repo.split("/")[1] in (".", ".."):
            parser.error("repository")
    if os.name == "nt":
        for path in (args.target, args.expect_cwd, args.observations):
            if path is not None and str(path).replace("/", "\\").startswith("\\\\"):
                parser.error("local filesystem path required")
    return args


def render_text(receipt):
    print("RunPreflight " + VERSION + " | offline receipt")
    requested = receipt["requested"]
    print("Requested model = %s   effort = %s" % (requested["model"] or "unspecified",
                                                  requested["effort"] or "unspecified"))
    for key, item in receipt["checks"].items():
        print("%-8s %-22s %s [%s]" % (item["status"].upper(), key, item["detail"], item["source"]))
        if "observed" in item:
            print("         observed = " + json.dumps(item["observed"], ensure_ascii=True))
        if item["suggestion"]:
            print("         " + item["suggestion"])
    if receipt["required"]:
        print("Required checks = " + ", ".join(receipt["required"]))
        print("Gate = " + ("unmet" if receipt["unmet"] else "passed"))


def _markdown_cell(value):
    import html

    if value is None:
        text = "—"
    elif isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    text = " ".join(text.replace("\r\n", "\n").replace("\r", "\n").splitlines())
    text = text.replace("\\", "\\\\")
    return html.escape(text, quote=True).replace("|", "\\|").replace("`", "&#96;")


def render_markdown(receipt):
    requested = receipt["requested"]
    lines = [
        "## RunPreflight " + _markdown_cell(VERSION) + " · offline receipt", "",
        "- Requested model: `" + _markdown_cell(requested["model"] or "unspecified")
        + "` · effort: `" + _markdown_cell(requested["effort"] or "unspecified") + "`",
    ]
    if receipt["required"]:
        gate = "UNMET (" + ", ".join(_markdown_cell(k) for k in receipt["unmet"]) + ")" if receipt["unmet"] else "PASS"
        lines.append("- Required gate: **" + gate + "** (required: "
                     + ", ".join(_markdown_cell(k) for k in receipt["required"]) + ")")
    else:
        lines.append("- Required gate: **REPORT ONLY** — no `--require` supplied; exit 0 does not certify any check.")
    lines.extend(["", "| Status | Check | Source | Detail | Observed |", "| --- | --- | --- | --- | --- |"])
    for key in CHECKS:
        item = receipt["checks"][key]
        lines.append("| " + " | ".join((
            _markdown_cell(item["status"].upper()), _markdown_cell(key), _markdown_cell(item["source"]),
            _markdown_cell(item["detail"]), _markdown_cell(item["observed"]) if "observed" in item else "—",
        )) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = arguments(sys.argv[1:] if argv is None else argv)
    try:
        external = evaluate(args.observations, args.run_id, args.github_repo, args.model, args.effort)
    except ValueError as exc:
        print("run-preflight: " + str(exc), file=sys.stderr)
        return 2
    checks = inspect_local(args.target, args.expect_cwd, args.show_paths)
    checks.update(external)
    checks = {key: checks[key] for key in CHECKS}
    required = sorted(set(args.require))
    unmet = [key for key in required if checks[key]["status"] != "verified"]
    receipt = {"schema_version": 1, "tool_version": VERSION,
               "requested": {"model": args.model, "effort": args.effort},
               "scope": {"run_id": args.run_id, "github_repository": args.github_repo},
               "checks": checks, "required": required, "unmet": unmet}
    if args.format == "json":
        print(json.dumps(receipt, indent=2, ensure_ascii=True))
    elif args.format == "markdown":
        sys.stdout.write(render_markdown(receipt))
    else:
        render_text(receipt)
    return 1 if unmet else 0


if __name__ == "__main__":
    sys.exit(main())

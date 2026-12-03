"""Validate and evaluate caller-supplied, redacted run observations."""

import json
import os
import re
import stat
from typing import Optional, Union


MAX_OBSERVATION_BYTES = 32 * 1024
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}")
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}/[A-Za-z0-9._-]{1,100}")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
RUNTIME_SOURCES = ("codex_app_server", "codex_doctor", "codex_run_metadata")

MISSING = {
    "model": (
        "The run has no supplied observation of its model.",
        "Supply the model reported by the actual run.",
    ),
    "effort": (
        "The run has no supplied observation of its reasoning effort.",
        "Supply the effort reported by the actual run.",
    ),
    "goal": (
        "The run has no supplied Goal evidence.",
        "Supply evidence of persistent Goal creation and readback or explicit unavailability.",
    ),
    "remote_visibility": (
        "GitHub repository visibility is unverified.",
        "Supply redacted GitHub visibility metadata for the intended repository.",
    ),
    "connector_account": (
        "The GitHub connector account is unverified.",
        "Supply the account login returned by the GitHub connector.",
    ),
    "connector_repository": (
        "GitHub connector read access to the repository is unverified.",
        "Supply a read result for the intended repository from the GitHub connector.",
    ),
    "local_push_auth": (
        "Current local Git push authentication is unverified.",
        "Confirm local Git authentication through your approved workflow if a push is required.",
    ),
}

GITHUB_CHECKS = ("remote_visibility", "connector_account", "connector_repository", "local_push_auth")

CONNECTOR_REPO_DETAILS = {
    "readable": "The supplied GitHub connector result records a successful repository read.",
    "denied": "The supplied GitHub connector result records a denied repository read.",
    "not_found": "The supplied GitHub connector result records a repository lookup with no visible result.",
    "unavailable": "The supplied evidence reports that GitHub connector repository access was unavailable.",
}

PUSH_AUTH_DETAILS = {
    "authenticated": "The supplied earlier local authentication succeeded. Current authentication is unverified.",
    "denied": "The supplied earlier local push authentication attempt was denied.",
    "missing_credentials": "The supplied earlier local push authentication attempt had no credentials.",
}


def _regular_file(file_info):
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    reparse_point = getattr(file_info, "st_file_attributes", 0) & reparse_flag
    if not stat.S_ISREG(file_info.st_mode) or reparse_point:
        raise ValueError("Use a regular observations file without symlinks.")
    if file_info.st_size > MAX_OBSERVATION_BYTES:
        raise ValueError("Observations must fit within 32 KiB.")


def _read_bytes(path):
    # The type check before open rejects ordinary special files. The flags and
    # descriptor checks also protect against replacement between check and open.
    flags = os.O_RDONLY
    for flag in ("O_NONBLOCK", "O_NOFOLLOW", "O_BINARY"):
        flags |= getattr(os, flag, 0)
    try:
        path = os.fsdecode(path)
        if os.name == "nt" and path.replace("/", "\\").startswith("\\\\"):
            raise ValueError
        before = os.lstat(path)
    except (OSError, TypeError, ValueError):
        raise ValueError("Supply a readable local observations file.") from None

    _regular_file(before)
    try:
        descriptor = os.open(path, flags)
        try:
            after = os.fstat(descriptor)
            _regular_file(after)
            if not os.path.samestat(before, after):
                raise ValueError("The observations file changed while it was opened.")
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                data = stream.read(MAX_OBSERVATION_BYTES + 1)
        finally:
            os.close(descriptor)
    except OSError:
        raise ValueError("The observations file could not be read.") from None
    if len(data) > MAX_OBSERVATION_BYTES:
        raise ValueError("Observations must fit within 32 KiB.")
    return data


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate observations keys are invalid.")
        value[key] = item
    return value


def _integer(text):
    if text != "1":
        raise ValueError("The only supported observations schema version is 1.")
    return 1


def _invalid_number(_text):
    raise ValueError("Observations must use the integer 1 for the schema version.")


def _fields(value, section, required=(), optional=()):
    if (
        not isinstance(value, dict)
        or set(required).difference(value)
        or value.keys() - set(required) - set(optional)
    ):
        raise ValueError(f"Invalid observations fields in {section}.")
    return value


def _identifier(value, pattern, field):
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise ValueError(f"Invalid observations identifier in {field}.")


def _enum(value, choices, field):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"Invalid observations value in {field}.")


def _validate_codex(codex):
    _fields(codex, "codex", optional=("runtime", "goal"))
    if "runtime" in codex:
        runtime = _fields(codex["runtime"], "codex.runtime", ("source",), ("model", "effort"))
        _enum(runtime["source"], RUNTIME_SOURCES, "codex.runtime.source")
        if "model" not in runtime and "effort" not in runtime:
            raise ValueError("Codex runtime observations need a model or effort value.")
        if "model" in runtime:
            _identifier(runtime["model"], LABEL, "codex.runtime.model")
        if "effort" in runtime:
            _enum(runtime["effort"], EFFORTS, "codex.runtime.effort")
    if "goal" in codex:
        goal = _fields(codex["goal"], "codex.goal", optional=("available", "created", "read_back"))
        if goal.keys() == {"available"} and goal["available"] is False:
            return
        if goal.keys() != {"created", "read_back"} or not all(
            isinstance(value, bool) for value in goal.values()
        ):
            raise ValueError("Use explicit Goal unavailability or two Goal evidence booleans.")


def _validate_github(github):
    _fields(
        github,
        "github",
        ("repository",),
        ("visibility", "connector_account", "connector_repository", "local_push_auth"),
    )
    repository = github["repository"]
    _identifier(repository, REPOSITORY, "github.repository")
    if repository.split("/")[1] in {".", ".."}:
        raise ValueError("Invalid observations identifier in github.repository.")
    if "visibility" in github:
        _enum(github["visibility"], ("public", "private", "internal"), "github.visibility")
    if "connector_account" in github:
        account = _fields(github["connector_account"], "github.connector_account", ("result",), ("login",))
        _enum(account["result"], ("observed", "denied", "unavailable"), "github.connector_account.result")
        if account["result"] == "observed":
            _identifier(account.get("login"), LOGIN, "github.connector_account.login")
        elif "login" in account:
            raise ValueError("An unavailable or denied connector account cannot include a login.")
    if "connector_repository" in github:
        _enum(github["connector_repository"], CONNECTOR_REPO_DETAILS, "github.connector_repository")
    if "local_push_auth" in github:
        _enum(github["local_push_auth"], PUSH_AUTH_DETAILS, "github.local_push_auth")


def _parse_observations(path):
    data = _read_bytes(path)
    try:
        receipt = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_pairs,
            parse_int=_integer,
            parse_float=_invalid_number,
            parse_constant=_invalid_number,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Observations must be a small UTF-8 JSON object.") from None
    _fields(
        receipt,
        "receipt",
        ("schema_version", "run_id"),
        ("codex", "app_server_goal", "github"),
    )
    if type(receipt["schema_version"]) is not int:
        raise ValueError("The only supported observations schema version is 1.")
    _identifier(receipt["run_id"], LABEL, "run_id")
    if "codex" in receipt:
        _validate_codex(receipt["codex"])
    if "app_server_goal" in receipt:
        if "goal" in receipt.get("codex", {}):
            raise ValueError("Supply only one Goal evidence form.")
        goal = _fields(receipt["app_server_goal"], "app_server_goal", ("threadId", "status"))
        _identifier(goal["threadId"], LABEL, "app_server_goal.threadId")
        _enum(goal["status"], ("active",), "app_server_goal.status")
    if "github" in receipt:
        _validate_github(receipt["github"])
    return receipt


def _check(status, source, detail, suggestion="", observed=None):
    check = {"status": status, "source": source, "detail": detail, "suggestion": suggestion}
    if observed is not None:
        check["observed"] = observed
    return check


def _runtime_check(setting, requested, observed, source):
    if requested is not None and requested != observed:
        return _check(
            "blocked",
            source,
            f"Supplied run metadata reports a {setting} that differs from the request.",
            f"Confirm the requested {setting} and collect metadata from the intended run.",
            observed,
        )
    return _check(
        "verified",
        source,
        f"Supplied metadata reports the {setting} for this run.",
        observed=observed,
    )


def _goal_check(goal):
    source = "supplied_codex_goal"
    if "available" in goal:
        return _check(
            "blocked",
            source,
            "Supplied evidence reports that persistent Goals were unavailable for this run.",
            "Use an ordinary Codex task or a control with verified Goal support.",
        )
    if goal["created"] and goal["read_back"]:
        return _check("verified", source, "Supplied evidence records persistent Goal creation and readback.")
    return _check(
        "unknown",
        source,
        "Supplied evidence is incomplete for persistent Goal creation and readback.",
        MISSING["goal"][1],
    )


def _app_server_goal_check(goal, run_id):
    source = "supplied_codex_app_server_goal"
    if goal["threadId"] != run_id:
        return _check(
            "unknown",
            source,
            "The supplied Codex App Server Goal belongs to a different thread.",
            "Supply the redacted Goal readback for the intended thread.",
        )
    return _check(
        "verified",
        source,
        "The supplied Codex App Server readback reports a persisted active Goal for this thread.",
        observed=goal["status"],
    )


def _account_check(account):
    source = "supplied_github_connector"
    if account["result"] == "observed":
        return _check(
            "verified",
            source,
            "The supplied connector result identifies the observed GitHub login.",
            observed=account["login"],
        )
    detail = {
        "denied": "The supplied GitHub connector account lookup was denied.",
        "unavailable": "The supplied evidence reports that GitHub connector account access was unavailable.",
    }[account["result"]]
    return _check(
        "blocked",
        source,
        detail,
        "Confirm the authorized GitHub account in the connector.",
    )


def _github_checks(github):
    result = {}
    if "visibility" in github:
        result["remote_visibility"] = _check(
            "verified",
            "supplied_github_repository_metadata",
            "Supplied GitHub metadata reports visibility for the intended repository.",
            observed=github["visibility"],
        )
    if "connector_account" in github:
        result["connector_account"] = _account_check(github["connector_account"])
    if "connector_repository" in github:
        value = github["connector_repository"]
        readable = value == "readable"
        result["connector_repository"] = _check(
            "verified" if readable else "blocked",
            "supplied_github_connector",
            CONNECTOR_REPO_DETAILS[value],
            "" if readable else "Confirm repository scope and connector read access.",
        )
    if "local_push_auth" in github:
        value = github["local_push_auth"]
        result["local_push_auth"] = _check(
            "unknown" if value == "authenticated" else "blocked",
            "supplied_local_push_history",
            PUSH_AUTH_DETAILS[value],
            MISSING["local_push_auth"][1],
        )
    return result


def evaluate(
    path: Optional[Union[str, os.PathLike]],
    run_id: Optional[str],
    github_repo: Optional[str],
    model: Optional[str],
    effort: Optional[str],
) -> dict[str, dict[str, str]]:
    """Evaluate redacted evidence against an independently supplied run and repository."""
    checks = {
        name: _check("unknown", "none", detail, suggestion)
        for name, (detail, suggestion) in MISSING.items()
    }
    if path is None:
        return checks

    receipt = _parse_observations(path)
    if run_id is None or receipt["run_id"] != run_id:
        detail = (
            "The observations have no independently supplied run ID."
            if run_id is None
            else "The supplied observations refer to a different run."
        )
        return {
            name: _check(
                "unknown",
                "supplied_observations_scope",
                detail,
                "Provide the intended run ID and observations for that run.",
            )
            for name in checks
        }

    codex = receipt.get("codex", {})
    runtime = codex.get("runtime", {})
    for name, setting, requested in (("model", "model", model), ("effort", "reasoning effort", effort)):
        if name in runtime:
            checks[name] = _runtime_check(
                setting, requested, runtime[name], f"supplied_{runtime['source']}"
            )
    if "goal" in codex:
        checks["goal"] = _goal_check(codex["goal"])
    elif "app_server_goal" in receipt:
        checks["goal"] = _app_server_goal_check(receipt["app_server_goal"], run_id)

    if "github" in receipt:
        github = receipt["github"]
        if github_repo is not None and github["repository"].lower() == github_repo.lower():
            checks.update(_github_checks(github))
        else:
            detail = (
                "The GitHub observations have no independently supplied repository scope."
                if github_repo is None
                else "The GitHub observations refer to a different repository."
            )
            for name in GITHUB_CHECKS:
                checks[name] = _check(
                    "unknown",
                    "supplied_observations_scope",
                    detail,
                    "Supply the intended owner/repo and observations for that repository.",
                )
    return checks

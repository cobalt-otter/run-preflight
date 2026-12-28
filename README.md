# RunPreflight

A read-only, offline CLI for the start of an AI coding task. It records what the local process can actually inspect, what Codex or GitHub reported for a specific run, and which checks still need evidence.

[中文说明](README.zh-CN.md) · [离线中文快速入门](quickstart.zh-CN.html) · [Evidence format](docs/observations.md)

## Run it

Use Python 3.9 or newer. Git 2.39+ enables the local repository checks. The CLI has no pip dependencies. Download and unpack the documentation bundle from [Releases](https://github.com/cobalt-otter/run-preflight/releases), open a terminal in the extracted folder, then run:

```sh
python3 run-preflight.pyz --version
python3 run-preflight.pyz --target . --expect-cwd . --format json
```

On Windows use `py -3` in place of `python3`. From a source checkout use `python3 run_preflight.py` in place of `python3 run-preflight.pyz`. The target is the current directory by default. Use a quoted absolute target to inspect another local directory.

## Try a synthetic receipt

```sh
python3 run-preflight.pyz --observations examples/demo.json --run-id demo-01 --github-repo example/demo --model demo-model --effort high --require model
```

The example reports the model as **verified**, the requested effort as **unknown**, and the persistent Goal as **blocked**. GitHub connector access is verified from the supplied record. Its local push attempt had missing credentials. Each claim includes its source, with a suggested next step for unresolved checks. This fixture represents a fictional run.

## Read the result

| Checks | Evidence and scope |
| --- | --- |
| `process`, `cwd`, `path`, `read_capability` | This running process, expected working-directory identity, target metadata, and actual enumeration of up to one directory entry. Add `--show-paths` to disclose the resolved paths. |
| `network`, `write_capability` | Unknown in the offline, read-only probe. A directory listing establishes a narrow read capability. |
| `git_repo`, `git_status`, `git_remote` | Working-tree identity, Git's index/tracked-file status, and presence of the direct local `remote.origin.url` key. The status detail reports clean or dirty. |
| `model`, `effort`, `goal` | Run-scoped redacted observations. The requested settings remain visible separately. The Goal accepts an active App Server readback or explicit creation/readback evidence. |
| `remote_visibility`, `connector_account`, `connector_repository`, `local_push_auth` | Separate run- and repository-scoped records. Historical push failures are labeled. Current local push authentication is never promoted from past success or connector access. |

**Verified** means the named observation was established using its stated source. **Blocked** means a comparison failed, an operation was denied, or a required resource was absent. **Unknown** means the evidence is missing, out of scope or unsafe to probe. Supplied observations are operator attestations. The CLI does not authenticate their origin or freshness.

The default exit code is **0** for a valid receipt, including one with blocked checks. Use repeatable `--require CHECK` to exit **1** when any named check is unverified. Exit **2** means invalid arguments or observations. Requiring `git_status` verifies that Git reported status, including a dirty worktree. See `--help` for the full check list.

Use `--format markdown` with GitHub Actions' `$GITHUB_STEP_SUMMARY` (for example `python3 run-preflight.pyz ... --format markdown >> "$GITHUB_STEP_SUMMARY"`) to render an escaped Markdown table. Add `--require` for a real gate; without it, the Markdown header explicitly labels the run `REPORT ONLY`.

## Inspection boundaries

Use a local filesystem and a stable checkout. Git status excludes untracked files and submodule working trees, and includes staged gitlink changes. Repository configuration includes, worktree extensions and linked-worktree layouts are guarded. Configured filters, external drivers, and split indexes can leave status unknown. The CLI never invokes Git transport, credential helpers, Codex inference or a write test. It discards Git diagnostics and filenames. Git itself may read tracked content to determine status.

Inputs are bounded to 32 KiB of observations and 64 CLI arguments. The local search examines up to 64 ancestors. Configuration and status output each have a 256 KiB limit; the ordinary index limit is 16 MiB. Each Git call has a two-second timeout. Stable inputs produce stable receipts without timestamps. Local paths are hidden by default. Operator-supplied labels can appear in output, so use redacted identifiers.

## Development

```sh
python3 -B -m unittest discover -s tests -v
python3 -B tools/benchmark.py
python3 -B tools/build_release.py
python3 -B dist/run-preflight.pyz --version
```

On one arm64 Mac with Python 3.9.6 and Git 2.56.1, seven full CLI processes on ten clean tracked files took a median of 192.1 ms (168.4–340.7 ms). All seven returned identical JSON. Wall time includes interpreter and Git startup. This is a small-fixture measurement, not a performance guarantee.

CI has Linux, macOS and Windows jobs. The build uses fixed archive metadata and produces a standalone Python zipapp, a ZIP with the guide and synthetic fixture, and `SHA256SUMS`. See [workflow runs](https://github.com/cobalt-otter/run-preflight/actions/workflows/verify.yml) for actual results.

[MITNC-1.0](LICENSE) · [Dependency notices](NOTICE.md) · [Changelog](CHANGELOG.md)

本分支中本项目有权授权的原创材料使用 [MITNC-1.0](LICENSE)。已发布的旧版、第三方组件和单独标注许可的快照，均保留各自的原许可。

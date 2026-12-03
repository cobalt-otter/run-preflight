# Redacted observation format · v1

Supply a local UTF-8 JSON file with `--observations FILE`, and name the intended run separately with `--run-id ID`. GitHub observations additionally require `--github-repo OWNER/REPO`. The file is optional. Leaving it out gives a local-only receipt.

Start with [the complete synthetic example](../examples/demo.json). The top level requires `schema_version` (the integer 1) and `run_id`. Each section below is optional. Omit a field when its value was not observed. The validator rejects extra fields, duplicate keys, invalid types, oversized input, and symlink or non-regular observation files. The run ID is case sensitive. Repository matching ignores ASCII case.

| Field | Allowed evidence |
| --- | --- |
| `codex.runtime` | An object with `source` and at least one of `model`, `effort`. Source labels are `codex_app_server`, `codex_doctor`, `codex_run_metadata`. Use only a value explicitly identified as the actual model or effort for this run. |
| `codex.goal` | Either `{"available":false}` for observed unavailability or `{"created":true,"read_back":true}` for creation followed by readback of the same persistent Goal. Partial boolean evidence stays unknown. |
| `app_server_goal` | The redacted projection `{"threadId":"demo-01","status":"active"}` from a documented `thread/goal/get` response. The thread ID must match the run ID. This confirms the supplied active readback. It does not attribute who created the Goal. Supply only one Goal form. |
| `github.repository` | Required inside the `github` object. Supply `OWNER/REPO` from the observed repository. |
| `github.visibility` | `public`, `private`, or `internal` from repository metadata. |
| `github.connector_account` | `{"result":"observed","login":"example-user"}`, or a `result` of `denied` or `unavailable` with the login omitted. |
| `github.connector_repository` | `readable`, `denied`, `not_found`, or `unavailable`. A lookup with no visible result blocks this read check. The repository’s existence can still be unknown. |
| `github.local_push_auth` | `missing_credentials`, `denied`, or `authenticated` from a prior local authentication outcome for this run and repository. Failures are labeled as historical blockers. Earlier success leaves present authentication unknown. |

Accepted effort labels are `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, and `ultra`. A label's inclusion in the format does not establish a model's capabilities. Run identifiers and model labels must start with an ASCII letter or digit and may contain letters, digits, dots, underscores, colons and hyphens, up to 128 characters.

## Collecting evidence

When you already have a trusted Codex App Server client, use its existing thread. An active `thread/goal/get` result contains Goal fields. Copy only `threadId` and `status` from `result.goal` into `app_server_goal`. A null, inactive, or unavailable readback cannot establish an active Goal. Leave the projection out. The CLI never creates Goals, starts an App Server or reads conversation history. [Codex App Server protocol](https://developers.openai.com/codex/app-server)

A model catalog, requested turn configuration, account subscription, or doctor configuration summary cannot establish which backend model or reasoning effort ran. If a documented diagnostic explicitly provides run-scoped runtime evidence, copy just those fields. Otherwise omit them. Raw doctor reports, protocol transcripts, Goal objectives and GitHub responses are outside this format. [Codex developer commands](https://developers.openai.com/codex/developer-commands)

The receipt states the source of each claim. A `supplied_*` source reports the caller's observation. A collector can be wrong or stale. Use independently chosen run IDs and repository scopes, and omit stale values.

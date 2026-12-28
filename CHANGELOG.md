# Changelog

## 1.1.0

- Added `--format markdown` for GitHub Job Summaries and PRs: renders the 16 checks in fixed order with escaped pipe, backtick, backslash and HTML characters, plus a required-gate summary row that explicitly distinguishes report-only exit 0 from `--require` gating. Exit code behavior is unchanged.
- Clarified in README and Markdown output that exit 0 without `--require` means a valid receipt was generated, not that all checks are verified.

## 1.0.0 · 2026-12-03

- First offline CLI for local process, working directory, filesystem and Git checks.
- Added run- and repository-scoped redacted evidence for Codex runtime settings, persistent Goals, GitHub visibility, connector identity and access, and local authentication history.
- Added deterministic text and JSON receipts, repeatable required checks, a standalone Chinese guide, and reproducible Python zipapp and documentation bundle.

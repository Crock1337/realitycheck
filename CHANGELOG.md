# Changelog

## 3.1.0

- Require matching viewport widths and post-action fit assertions for recognized layout requirements.
- Check expected amounts, currencies and explicit two-click requirements before accepting browser evidence.
- Surface inadequate assertions in plan previews and task quality gaps. Allow stronger replacements without losing the task.
- Add regression tests for a broken cart and a mobile overflow.

## 3.0.0

- Create a checklist from the original message with begin_prompt. Support nested criteria in numbered and bulleted requests, including quoted labels.
- Require a final audit for guarded and prompt-based tasks. Migrate clients to check audit_required after verify_task and call audit_task with the original prompt.
- Bind completion to the latest run and preserve the audit requirement across server restarts with local history enabled.
- Accept prompt-based task files in the CLI and audit before returning success. Retain legacy numbered outlines.

## 2.3.0

- Detect weak UI transition checks and support hidden elements.
- Report criterion coverage, quality gaps and regressions across attempts.
- Add audit_task to check prompt identity and recorded evidence.
- Extend advisory review for possible placeholder implementations.

## 2.2.0

- Mix browser steps, GET contracts, SQLite counts and named command assertions in one task.
- Add JSON receipts with integrity checks and load Chromium only for browser steps.
- Preserve existing browser plan hashes and bind fixture-based checks to their configuration.

## 2.1.0

- Recognize common Russian and English web requests and preview the checklist with --analyze.
- Resume paused tasks and optionally restore checkpoints after MCP restarts.
- Add analyze_prompt, task_status, compact verification and advisory --review-changes.

## 2.0.0

- Add guarded numbered tasks, locked checks, partial and skipped statuses and terminal reports.
- Include UserPromptSubmit and Stop hooks for Claude Code and Codex CLI.
- Preserve the existing CLI and plan-based MCP tools.

## 1.2.0

- Check supplied tests against an optional independent list of requirement and viewport pairs.
- Surface omitted checks in previews and reports.
- Pin a reviewed plan hash in the CLI or MCP to reject unexpected changes before execution.

## 1.1.0

- Add optional SQLite history and list_runs for resuming verification across client restarts.
- Include remaining failures, unverified checks and the current verdict in run comparisons.
- Give each of the 12 skills examples and explicit stopping conditions.

- Recheck screenshot hashes on status reads and refuse invalid comparisons.
- Prevent comparisons of a run with itself.
- Replace generated skills on upgrade and roll back failed catalog swaps.
- Add CLI plan validation and separate browser, evidence, rendering and transport modules.

## 1.0.0

- Published 12 standalone skills and a local marketplace builder for Claude Code and Codex.
- Added 10 MCP tools for checklist review, execution, diagnostics, evidence and regression comparison.
- Added filtered reports, before and after screenshots, changed-pixel counts and masks.
- Added scalar JSON checks, console error counts, basic accessibility checks and local load budgets.
- Added an isolated setup command. Run it from the same checkout when upgrading from 0.1.0.
- Python 3.11 or newer and Pillow are now required. The MCP run index is process-local.

## 0.1.0

- Initial local runner, verification skill, HTML evidence and demo cart.

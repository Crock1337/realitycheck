# How RealityCheck runs a check

The plugin supplies instructions and an MCP server entry point. The agent maps the user request to a plan. Only the supplied assertions run. The local CLI accepts the same plan without a model.

```mermaid
flowchart TD
  A["Claude Code or Codex"] --> B["MCP adapter"]
  C["CLI"] --> D["Plan validation"]
  B --> D
  D --> E["Run checks"]
  E --> F["Fresh Chromium context"]
  F --> G["Record results and image hashes"]
  G --> H["Memory or SQLite"]
  G --> I["HTML and JSON"]
  B --> J["Inspect or compare"]
  J --> H
  J --> K["Validate image hashes"]
  K --> L["Status or visual comparison"]
```

## Where to make changes

| Module | Responsibility |
| --- | --- |
| [models](rc_core/models.py) | Validate inputs, decide if a final assertion exists, compute a normalized plan hash |
| [browser](rc_core/browser.py) | Apply one check in an isolated context, gather metrics and capture the final viewport |
| [runner](rc_core/runner.py) | Manage browser lifecycle, assemble rows, run diagnostics and repeated samples |
| [evidence](rc_core/evidence.py) | Index snapshots, validate image integrity, reject invalid comparisons |
| [history](rc_core/history.py) | Persist an optional per-directory index and recover run paths after restart |
| [dashboard](rc_core/dashboard.py) | Render local HTML, JSON and visual differences |
| [server](rc_core/server.py) | Adapt synchronous operations to MCP stdio |
| [realitycheck.py](realitycheck.py) | Parse CLI arguments and preserve the public Python imports |
| [install.py](install.py) | Assemble both local marketplaces and register selected clients |

## Evidence lifetime

1. The plan hash covers the normalized URL, order, widths and steps. It cannot establish whether the agent included every original requirement.
2. Each run gets a new directory and an ID. Browser contexts do not share cookies. The application may retain server state.
3. At recording time the index retains each available screenshot's SHA-256. Status reads recheck the current files against those digests. Missing or changed images invalidate the corresponding rows. Comparing, recapturing the affected stored image or regenerating a report requires intact evidence.
4. Static HTML and JSON describe the original observation. They do not update when files later change. A checksum detects file changes against the recorded digest. It is not a digital signature.
5. By default the index holds 50 runs per process. Eviction and restart forget metadata without deleting temporary files. Only review trusted local fixtures. Keep captured data private.

6. When RC_HISTORY_DIR is set, the server opens a SQLite index and writes screenshots to run-specific directories. Clients using the same directory share history. Lookups use recorded IDs and reconstruct report paths under that directory. list_runs deliberately returns no verdict. Recheck integrity via get_verification_status.

## Installation and upgrades

Source skills live in [skills](skills). The two clients require different manifests. The installer renders both into a staging directory, with the same version, skill files and absolute Python path. It replaces the generated plugin and two catalogs, rolling back handled filesystem failures. The registration commands run afterward and may succeed independently. Keep the original checkout and run setup again after an update.

## Testing

Run `python -m unittest -v` inside the prepared virtual environment. [Architecture tests](tests/test_architecture.py) isolate filesystem state and exercise failure cases. [Integration tests](tests/test_integration.py) use local fixtures, Chromium and a real stdio client. The [agent evaluation scenarios](CONTRIBUTING.md#agent-evaluation) still require live client sessions.

## Numbered tasks

The plugin bundles UserPromptSubmit and Stop commands from [guard.py](rc_core/guard.py). A session-scoped ticket links the original outline digest to one task ID. [tasks.py](rc_core/tasks.py) retains its criteria and accepted tests in memory. The runner reconstructs the whole checklist for every attempt. [stages.py](rc_core/stages.py) recomputes progress from evidence, including when status reads invalidate an image. The Stop command checks the completion receipt and images. This is workflow guidance on a trusted local machine. It cannot detect unrelated edits after the last verification. Run again after any change.

## Automatic scope and recovery

The submit hook, analyze_prompt, begin_prompt and the CLI share [contract.py](rc_core/contract.py). Only the hook binds the generated outline. An unrelated prompt suspends the guard until the same session resumes it. A new guarded request supersedes that ticket.

With RC_HISTORY_DIR enabled, task_memory.py checkpoints task metadata and assertion digests in SQLite. After a cache miss, tasks.py loads metadata and requires matching test inputs before replay. A checkpoint never grants a passing verdict. Use one active writer per task. Compact responses reduce the returned data while preserving full browser execution. The standalone review.py reads Git changes independently and cannot affect verification.

## Local checks

A check carries browser steps or one typed local specification. The runner dispatches API, SQLite and CLI assertions to [local.py](rc_core/local.py) in checklist order. Only browser steps need a Playwright session. SQLite and CLI resolve names through the environment provided by the operator. The fixture configuration digest participates in plan and task identity. Browser-only plans omit the optional local field for compatibility.

Each completed local assertion writes a numbered JSON receipt. The evidence store indexes its digest. Status reads and Stop validate the corresponding receipt or screenshot. A failed comparison yields FAIL. Missing configuration, timeouts and unavailable evidence leave the row UNVERIFIED. Reports compare local verdicts without pixel analysis.

## Quality review

Numbered tasks apply [quality.py](rc_core/quality.py) before locking new assertions. Insufficient transition evidence stays pending without executing that check. Accepted checks run again on each attempt. Prior passing IDs survive checkpoints, and stages.py recomputes coverage and regressions from the current rows on every integrity read.

The submit hook stores a normalized prompt digest alongside the outline digest. audit_task compares the caller's source with that digest, checks the ordered criterion IDs and labels, then reads the integrity-checked run. Legacy unguarded begin_task calls fall back to the outline. An audit cannot observe edits after a run or establish semantic equivalence. Only a successful audit can complete a guarded run.

## Run and task verdicts

The stored evidence describes a run. verify_task returns checks_passed for that result and withholds verified on guarded or prompt-based tasks until audit_task. A new attempt clears prior completion before execution. The guard binds a successful audit to the current session nonce, task ID and run ID. It rechecks the evidence files at Stop. A stale audit cannot approve a replacement task. A mismatched audit on the current run revokes its completion.

The hooks remain executable with the standard library. The parser stores no raw prompt separately. The generated outline, reports and client history can include text from the original request. Avoid sensitive data.

## Evidence matching

[matching.py](rc_core/matching.py) compares explicit viewport and monetary constraints against the proposed check. The plan preview and runner use the same predicate. Numbered tasks apply it to the frozen criterion before assertion locking and then apply the UI transition rules. A mismatch skips execution and remains UNVERIFIED. The runner still checks exact browser text and measures actual overflow for accepted tests.

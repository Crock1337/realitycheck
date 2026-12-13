# RealityCheck

**Your AI says it’s done. Make it prove it.**

A local acceptance testing plugin for **Claude Code** and **Codex CLI**. Verify browser behavior, local GET endpoints, SQLite row counts and named CLI commands in a single checklist. Inspect screenshots and JSON receipts for each run.

![Cart demo showing the two failures fixed and typography pending](demo.svg)

[Architecture](ARCHITECTURE.md) · [Install](#install) · [Run the demo](#run-the-demo) · [Skills](#skills) · [MCP reference](#mcp-reference) · [Limitations](#limits-and-privacy)

## 3.1 · Check the amount and the viewport

A cart can display a total and still charge the wrong amount. A layout can fit a desktop and overflow a phone. RealityCheck now compares recognized requirements with the proposed test before running it.

| Requirement | Insufficient check | Evidence to supply |
| --- | --- | --- |
| При двух добавлениях сумма 1000 ₸ | The total is visible | Click twice, then check the exact total text including currency |
| Страница помещается на экране 390 px | The page fits at 1280 px | Run `fits` at 390 px after the final action |

```json
{"requirement":"5.1","steps":[{"action":"click","selector":"#add"},{"action":"click","selector":"#add"},{"action":"text","selector":"#total","value":"1000 ₸"}]}
```

```json
{"requirement":"6.1","width":390,"steps":[{"action":"fits"}]}
```

For plans, inspect `quality_gaps` in verify_requirements using one-based row numbers. For tasks, verify_task returns gaps keyed by criterion ID. Weak checks remain UNVERIFIED and can be replaced in the same task. A valid test that detects broken behavior returns FAIL and stays locked. Fix the app and replay it.

**Reproduce the regression** with `.venv/bin/python -m unittest tests.test_matching -v`. In the six-step cart exercise the weak checks previously earned 8/8. With this update they earned 6/8. The stronger checks found a wrong total and 170 px of horizontal overflow. The fixed cart passed 8/8 and the final audit.

These rules recognize selected English and Russian phrases. Use one monetary target per criterion, with a price or total label and an explicit currency. Supported currencies include KZT, USD, EUR and RUB. Write thousands with spaces or without grouping. For a mobile fit requirement with no explicit width, use 320–480 px. Keep each viewport separate. These checks cannot infer which product or selector is correct. Browser text must still match the actual displayed text exactly.

## 3.0 · Verify the original request

RealityCheck now builds the checklist directly from the first message. The agent can inspect the split before writing any tests. Try this prompt in Claude Code or Codex CLI with trusted hooks enabled.

```text
1. Check the cart title and the empty state
2. Show "Shipping and returns"
3. Check the API, CLI and SQLite
```

These three steps produce six criteria. The quoted label stays together. If the agent tests only the title, step 1 is PARTIAL, the other two are SKIPPED and coverage is 16.67%. Preview a request locally with `python realitycheck.py --analyze "Check the API, CLI and SQLite"`.

### Upgrade from 2.x

Update the checkout and reinstall using the [installation instructions](#install). Preserve any project-specific environment settings and restart the clients. Finish or restart old in-progress tasks before switching versions.

1. Call `begin_prompt(url, prompt, guard_id)` with the **whole initial message**, including RC! when present. For CLI and SQLite alone use `local` as the URL. Compare the returned IDs and labels with the request. A recognized numbered or bulleted line can have several independent criteria.
2. Submit checks to `verify_task`. Reruns replay earlier tests. When all criteria pass, prompt-based and guarded tasks return `checks_passed=true`, `audit_required=true` and **`verified=false`**. Compact mode follows the same rules.
3. Call `audit_task(task_id, original_prompt)` with the same source text. Require both `scope_matches` and `verified`. A later run requires another audit. The Stop hook checks the active session, run and evidence. It can remind an agent up to three times. It cannot force a client to continue.

**Compatibility.** Unguarded `begin_task` still accepts a reviewed numbered outline. Standalone `--task` files accept either `prompt` or `outline` and run the audit automatically. Stored reports and get_verification_status describe the check run. Use audit_task for the final task verdict.

**Scope limits.** Automatic splitting uses Russian and English patterns. Review the preview for missing or unrelated criteria. Recognized lists preserve step numbers and protect common quoted phrases, inline code and parenthesized groups from automatic conjunction splitting. Use RC! with numbered lines and explicit | separators to control the split manually. Up to 30 criteria, 480 characters each and 16,000 characters per prompt are supported. Invalid or unsupported prompts produce an inactive preview with a reason. They do not receive automatic coverage. An exact digest match does not establish that the tests prove the user's intent.

## 2.3 · Catch weak checks and regressions

“Clicking Add increments the count” needs evidence that the value changed. In a numbered task a visibility check alone leaves that criterion UNVERIFIED. Submit a stronger test for the same ID.

```json
{"requirement":"1.1","steps":[
  {"action":"text","selector":"output","value":"0"},
  {"action":"click","selector":"#add"},
  {"action":"text","selector":"output","value":"1"}
]}
```

- **quality_gaps** explains which proposed checks were too weak. They can be replaced before locking. Accepted assertions stay locked even when execution fails.
- **coverage_percent** counts passing criteria divided by all criteria, including skipped ones. Two finished steps and two half-finished steps out of six can mean four of eight criteria passed, or 50%.
- **regressions** lists IDs that passed on the previous attempt and no longer pass, including lost evidence. Fix the cause and rerun the task.
- **audit_task** compares the supplied original prompt with the submit hook digest and checks the latest recorded scope and evidence. Include RC! when used. For unguarded begin_task supply the numbered outline. After code changes run verify_task again before auditing.

The transition rule recognizes selected English and Russian action phrases. It looks for different text or a hidden/visible transition on the same selector around the last action. For simple integer changes it also checks direction when specified. It cannot determine whether the agent chose the right selector or whether the checklist captured every intent. Standard unguarded verify plans do not use this rule.

Run `--review-changes` to flag possible empty functions, fixed promise results and placeholder messages in tracked additions. Inspect each match manually. The scan is advisory and independent of the test verdict.

## 2.2 · Verify the UI and backend together

Try “Проверь API, SQLite, CLI и заголовок страницы”. Supply the local app URL, expected outcomes and approved fixture names. Use one `local` assertion or browser steps per check in verify or verify_task. Missing checks stay pending. Every retry runs the whole checklist.

| Kind | Example local assertion | What it checks |
| --- | --- | --- |
| API | `{"kind":"api","path":"/cart","status":200,"fields":{"cart.count":0}}` | GET status and optional nested scalar fields |
| SQLite | `{"kind":"sqlite","fixture":"shop","table":"orders","where":{"state":"new"},"count":2}` | Read-only row count with optional equality filters |
| CLI | `{"kind":"cli","fixture":"summary","exit_code":0,"stdout":"Empty"}` | Exit code and optional exact UTF-8 output after removing a final line ending |

Use `"url":"local"` for SQLite and CLI alone. Chromium starts only for browser steps. API checks use IPv4 loopback on the app port with root-relative paths, no queries and no redirect following. Field checks support dot-separated object keys and JSON bodies up to 1 MiB. CLI checks allow 10 seconds and compare up to 64 KiB of output.

### Try the local example

After installation run this in the checkout on Linux or macOS. It creates a disposable SQLite database and a fixed demo command.

```sh
export RC_FIXTURES="$(.venv/bin/python - <<'PY'
import json, sqlite3, sys, tempfile
from pathlib import Path
db = Path(tempfile.mkdtemp()) / "shop.db"
with sqlite3.connect(db) as conn:
    conn.execute("CREATE TABLE orders(id INTEGER)")
print(json.dumps({"databases":{"shop":str(db)}, "commands":{"summary":[sys.executable,"-I","-c","print('Empty')"]}}))
PY
)"
.venv/bin/python realitycheck.py --task examples/local.json
unset RC_FIXTURES
```

For your own fixtures set RC_FIXTURES to a JSON object like the one above before installation. The installer copies it into local MCP configuration. Use absolute paths and fixed argument lists. Keep secrets out of configuration. Only enable trusted repeatable commands. They run with your permissions on every retry, without a shell, inheriting only PATH, LANG and SYSTEMROOT when available. Without configuration CLI and database checks stay UNVERIFIED.

Changes to RC_FIXTURES affect the plan hash for CLI and SQLite. Start a fresh reviewed task after reconfiguration. JSON receipts record observed HTTP status, counts, exit codes or output match flags. They omit response bodies and CLI output. Missing or altered receipts invalidate the affected result on integrity checks.

## 2.1 · Start with an ordinary web request

With trusted hooks enabled, try “Сделай интернет-магазин с регистрацией, корзиной, оплатой, админкой, красивым дизайном и мобильной адаптацией.” The local parser proposes six numbered lines. Review the split before implementation. A vague goal such as beautiful design needs a human decision or measurable criteria.

```sh
python realitycheck.py --analyze "Build a website with login, cart and checkout"
python realitycheck.py --review-changes
```

The preview leaves session state untouched. Auto mode recognizes common Russian and English commands and splits punctuation and conjunctions. It can miss requests or split related words. Questions ending in a question mark, fenced code and unnumbered text with pipes skip automatic parsing. For precise scope use the numbered format below.

Run the optional review in a Git checkout. It flags possible placeholders on tracked lines added since HEAD and suggests checks based on project files. It excludes untracked files and runs no suggested commands. Review hints cannot mark a task complete.

### Resume a task

Say `продолжай` or `continue` in the same client session to resume a paused task. By default the server keeps up to 50 tasks in memory. For restart recovery, set an absolute, project-specific `RC_HISTORY_DIR` during installation. Keep the task ID and original test inputs available. The optional tasks.sqlite3 contains the URL, outline, progress, guard reference and assertion hashes. After a server restart, call task_status and resubmit the original checks for every ID in resubmit. Changed checks are rejected. If the originals are lost, disclose the gap and start a fresh reviewed task. A new client session needs a new guard.

## 2.0 · Finish every step

For local web tasks, submit one numbered instruction per line in Claude Code or Codex CLI. Use a vertical bar to separate independently testable parts. Use the explicit RC! marker when the URL is already known.

```text
RC!
1. Show the cart title at http://127.0.0.1:3000/
2. Start with an empty cart
3. Show Add | Increment the count on click
4. Show Clear | Reset the count on click
5. Fit the page at 390 px
6. Keep the console free of errors
```

With trusted plugin hooks enabled, a fully numbered multiline prompt containing an HTTP localhost or 127.0.0.1 URL with an explicit port also activates this workflow without RC!. Only use disposable local fixtures. The app and hooks must run under the same local user.

The submit hook binds the prompt and proposed outline to the turn. The agent calls begin_prompt and receives criterion IDs. In verify_task, the requirement field is an ID such as 3.2. Every retry replays earlier assertions. Fix the app and send checks only for outstanding gaps, or send an empty list to repeat. A changed assertion, a duplicate test reused for two outcomes or a shortened guarded outline is rejected. To correct an erroneous test, start a new reviewed prompt and disclose the change.

| Stage | Meaning |
| --- | --- |
| DONE | All listed criteria passed |
| PARTIAL | Some passed and some remain |
| SKIPPED | No checks were supplied |
| FAILED | At least one failure and no passes |
| UNVERIFIED | Checks lack usable evidence and none passed |

The Stop hook requests further work up to **three times per prompt** while incomplete. It cannot force a model to continue, override permissions or guarantee that the chosen assertions capture the meaning of every sentence. A new guarded request replaces the previous guard. Unrelated questions pause unfinished tasks. On a real blocker, report INCOMPLETE and the missing evidence. Guard state under ~/.cache/realitycheck/guards contains a prompt digest, pending IDs and evidence references. Reports contain criterion text. Keep sensitive data out of prompts and screenshots.

### Terminal only

Run `.venv/bin/python realitycheck.py --task examples/six-steps.json` against a running fixture matching the selectors. The example omits four of eight criteria intentionally. It prints progress for each step and exits 1 until everything passes. Exit 0 means all supplied criteria passed. Invalid input exits 2. This standalone command has no client hooks. Run `.venv/bin/python -m unittest -v` to exercise the six-step scenario with the bundled disposable server.

## Install

Use Python 3.11+ with venv and a recent Claude Code or Codex CLI supporting plugins. Run from a terminal.

```bash
git clone https://github.com/Crock1337/realitycheck.git
cd realitycheck
python3 install.py --setup claude codex
```

For a single client, omit the other name. Restart your client. To upgrade, pull changes in the same checkout and repeat the setup command. If the marketplace points to another location, update that original checkout.

The installer creates a local .venv, installs [dependencies](requirements.txt) and downloads Chromium headless shell. It builds a marketplace under .local-market and registers it in each requested client's user settings. Keep the checkout in place. The generated manifests reference absolute local paths. To inspect without registering, run `python3 install.py --setup` without client names.

Already have Chromium? Set `RC_CHROMIUM` to its absolute path before setup. On Linux, if system libraries are missing, review the packages requested by `.venv/bin/python -m playwright install-deps chromium` before installing them. On Windows use `.venv\Scripts\python.exe` in place of `.venv/bin/python`.

## Run the demo

```bash
.venv/bin/python -m unittest -v
```

Open the two HTML paths printed by the tests. One shows the initial run. The other compares that run with a fixed cart, including a pixel mask for every comparable pair. Filter by status, search a requirement and expand a row to inspect its screenshot.

The demonstration uses a disposable local HTTP server. Clear initially does nothing and a 500 px element overflows a 390 px viewport. The test repairs both in the fixture and reruns exactly the same plan. Typography remains a human decision. The test passes when these outcomes are detected.

## Try your own app

Start your trusted local test app, then try this request in Claude Code or Codex.

> Use RealityCheck on http://127.0.0.1:3000/. Check that the counter starts at zero, Add increases it to one, Clear resets it and the cart fits at 390 px. Show your checklist first. Report any missing evidence.

Claude Code also offers `/realitycheck:verify`. In Codex choose the verify skill in the skills menu. Review the proposed checks before executing. Ask for a new run after the fix, then compare the two run IDs in the same MCP session or with [local history](#local-history).

## Skills

| Stage | Skills | Evidence |
| --- | --- | --- |
| Plan | [requirements](skills/requirements/SKILL.md) · [verify](skills/verify/SKILL.md) | Explicit acceptance criteria and SHA-256 |
| Interact | [frontend-check](skills/frontend-check/SKILL.md) · [backend-check](skills/backend-check/SKILL.md) | Browser interactions, API, SQLite and CLI checks |
| Inspect | [responsive-check](skills/responsive-check/SKILL.md) · [accessibility-check](skills/accessibility-check/SKILL.md) | Overflow and potential labeling issues |
| Measure | [performance-check](skills/performance-check/SKILL.md) · [dependency-check](skills/dependency-check/SKILL.md) | Local load samples and runtime versions |
| Compare | [regression-check](skills/regression-check/SKILL.md) · [visual-diff](skills/visual-diff/SKILL.md) | Regressions, image pairs and changed pixels |
| Deliver | [evidence](skills/evidence/SKILL.md) · [final-report](skills/final-report/SKILL.md) | Screenshot paths, JSON and interactive HTML |

## Catch missing requirements before a run

Try the [incomplete cart plan](examples/cart-review.json) with no running app:

```bash
.venv/bin/python realitycheck.py --validate examples/cart-review.json
```

The sample expects the cart to fit at 390 and 1280 px and asks for order export. Only desktop has a check. The preview returns `missing: [1, 3]` and exits 1. Even if the desktop passes, the other two rows remain UNVERIFIED in HTML and JSON.

1. Write the optional `expected` list from the original request **before** drafting tests. Each entry has a requirement and optional width (default 1280). Review it for omissions. The tool cannot discover requirements missing from both lists.
2. Add checks using the same titles and widths. Each pair is unique. Checks outside the reviewed list are rejected. Empty steps mark manual work. Preview indices start at 1 in expected order.
3. Keep the preview's plan_sha256. Run `.venv/bin/python realitycheck.py plan.json --expect-sha256 HASH` with that value. A changed plan stops before Chromium opens. On MCP pass expected_sha256 alongside plan to verify.

The hash identifies the normalized plan, not the app build. Existing plans without expected retain their original hashes.

## Run without a model

Save this as plan.json. Adapt selectors and expectations to your own test app.

```json
{
  "url": "http://127.0.0.1:3000/",
  "checks": [
    {"requirement":"Add one item","steps":[
      {"action":"text","selector":"output","value":"0"},
      {"action":"click","selector":"#add"},
      {"action":"text","selector":"output","value":"1"}
    ]},
    {"requirement":"Fit on mobile","width":390,"steps":[{"action":"fits"}]},
    {"requirement":"Review typography","steps":[]}
  ]
}
```

Preview the checklist without Chromium using `.venv/bin/python realitycheck.py --validate plan.json`. Exit 0 means each check ends in an assertion, 1 indicates gaps and 2 means the plan is invalid. Previewing a plan does not test the app.

Run `.venv/bin/python realitycheck.py plan.json`. Exit 0 requires every supplied check to pass. The example intentionally includes a manual check, so it exits 1. Results are stored in an OS temporary directory. Copy the entire directory to keep the evidence together.

Each requirement starts in a fresh browser context. Server data persists. Use CSS selectors. Each plan accepts 1–30 checks of up to 20 steps each, widths 320–2400, default 1280, height 800.

| Action | Inputs and meaning |
| --- | --- |
| click, fill | Selector and, for fill, a nonempty value. End with a separate assertion. |
| hidden | Selector must be hidden or absent. Pair with visible or text to prove a transition. |
| visible, text | Selector and, for text, exact trimmed visible text as value. |
| fits | Horizontal document overflow only. |
| json | Standalone check on a JSON GET URL. Selector is the top-level key. Value is a JSON scalar encoded as a string, e.g. `"0"` for number zero. |
| load_ms | Positive integer budget as a string for initial navigation through load. |
| a11y | Checks missing image alt attributes and a subset of unnamed controls. |
| no_errors | Checks console errors and uncaught exceptions observed up to the step. |

## MCP reference

The server uses stdio. Running `.venv/bin/python realitycheck.py` without a plan starts it. The plugin handles this for you.

| Tool | Arguments | Result |
| --- | --- | --- |
| audit_task | task_id, original_prompt | Compare source, recheck evidence and finalize the latest run |
| begin_prompt | url, prompt, optional guard_id | Create a task directly from the original request |
| begin_task | url, outline, optional guard_id from the submit hook | Frozen task ID and criterion IDs |
| analyze_prompt | prompt | Preview automatic scope without binding a task |
| task_status | task_id | Original criteria, pending IDs and checks to resubmit |
| verify_task | task_id, checks, optional compact | Full rerun with checks_passed and audit_required |
| verify_requirements | plan | Checklist, missing assertions and plan hash |
| verify | plan, optional expected_sha256 | Run ID, verdicts and report path |
| check_responsive | url, optional widths | Defaults to 390, 768 and 1280 |
| measure_performance | url | Three samples and median when all succeed |
| collect_console_errors | run_id | Counts per check, without console text |
| dependency_status | none | Runtime versions and Chromium availability |
| list_runs | optional limit (1–50) | Newest run IDs, times, plan hashes and report paths |
| get_verification_status | run_id | Recorded result with current evidence integrity |
| capture_screenshot | run_id, check_number | Stored screenshot path and current hash, indexed from 1 |
| compare_runs | before, after | Same-plan status changes and visual comparison |
| generate_report | run_id | Rebuilds the HTML and JSON from stored observations |

## Local history

By default, the MCP process remembers the last 50 runs. Restarting clears that index. Reports on disk survive until temporary files are cleaned up. A different URL, width, order or assertion changes the plan hash. Comparisons require two distinct runs with identical plan hashes and intact evidence. A missing or modified screenshot or receipt turns the affected status into UNVERIFIED on the next status request. Saved HTML and JSON remain snapshots.

To keep runs across restarts, opt in when installing. Use a dedicated private directory outside your Git checkout. Example for a Linux or macOS terminal:

```bash
RC_HISTORY_DIR="$HOME/.local/share/realitycheck/cart" python3 install.py --setup claude codex
```

The installer records that absolute directory in the local plugin configuration. Restart both clients. For standalone CLI runs, export the same variable in your shell. Check the storage field returned by list_runs. It should be sqlite. Client caches may require reinstalling the local plugin when switching settings at the same version.

With persistence enabled, runs.sqlite3 stores result metadata. Each run has a directory containing screenshots and reports. The history has no automatic deletion. Keep unrelated projects in separate histories. To clear one, stop the clients and remove only its dedicated directory after backing up any required evidence.

### Compare from a fresh session

1. Use list_runs to find the relevant times and matching plan hashes. Verify the build identity separately.
2. Call get_verification_status for both IDs. Check for altered screenshots and missing requirements.
3. Call compare_runs with distinct IDs. Read after_verified, failed and unverified even when regressions is zero. An unchanged failure still needs work.

## Limits and privacy

- Use disposable local apps and synthetic data. Clicks can change server data. Never put secrets in checks. Screenshots may contain sensitive information.
- For network checks only HTTP localhost or 127.0.0.1 with an explicit port and no query or fragment is accepted. Cross-origin HTTP resources and WebSockets are blocked. Some apps depend on these. This is not a sandbox.
- The agent sees requirement names, result metadata and paths. Review artifacts before sharing. No independent AI account is needed for the CLI.
- A pass applies only to supplied assertions. Review omitted requirements yourself. Unavailable pages, manual checks and missing final assertions remain unverified. Pixel changes need human review. The accessibility and timing checks cannot establish WCAG compliance or production performance.
- To remove the integration, uninstall realitycheck@realitycheck-local in each client and remove its local marketplace before moving the checkout.

## Development

See [contributing](CONTRIBUTING.md), [release history](CHANGELOG.md) and the [MIT license](LICENSE).

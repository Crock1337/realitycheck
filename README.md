# RealityCheck

**Your AI says it's done. Make it prove it.**

Local acceptance checks for **Claude Code** and **Codex CLI**. A skill translates your request into a checklist. An MCP server drives Chromium and returns an HTML report, JSON and screenshots. No separate AI key or hosted dashboard.

> Add an item, empty the cart, check the mobile layout and review typography.

| Requirement | Result | Evidence from the included demo |
| --- | --- | --- |
| Add an item | 🟢 PASS | Counter changed from 0 to 1 |
| Empty the cart | 🔴 FAIL | Counter stayed at 1 after Clear |
| Fit at 390 px | 🔴 FAIL | Page wider than viewport |
| Review typography | 🟡 UNVERIFIED | Requires human judgment |

## Try it locally

Use Python 3.11 or 3.12, Git and a recent Claude Code or Codex CLI with plugin support. Linux/macOS shell:

```bash
git clone https://github.com/Crock1337/realitycheck.git
cd realitycheck
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "mcp==1.29.0" "playwright==1.62.0"
python -m playwright install chromium
python -m unittest -v
```

Open the printed HTML path. The demo test succeeds when the two deliberate bugs are caught. It also runs an all-green case over real MCP stdio. If using a system Chromium, set RC_CHROMIUM to its absolute executable path instead of downloading a browser.

## Install once

```bash
python install.py claude codex
```

Pass only `claude` or `codex` if you use one. The installer builds the skill, two manifests and stdio configuration in .local-market and registers the plugin in each selected CLI's user settings. Run without arguments to inspect the generated files first. Keep this folder and virtual environment in place. Restart your client.

- Claude Code — `/realitycheck:verify Check the cart on http://127.0.0.1:3000/ against my original request`
- Codex — select the RealityCheck verify skill from the skills menu or ask “Use RealityCheck to verify my original requirements on http://127.0.0.1:3000/”.

Ask for the checklist before running and compare it with your request. When fixing a bug, rerun the same plan and compare the SHA-256 values. A changed hash means the plan changed.

## Run without a model

Save this as plan.json and adapt the selectors to your running test app.

```json
{
  "url": "http://127.0.0.1:3000/",
  "checks": [
    {"requirement":"Add an item","steps":[
      {"action":"text","selector":"output","value":"0"},
      {"action":"click","selector":"#add"},
      {"action":"text","selector":"output","value":"1"}
    ]},
    {"requirement":"Fit on mobile","width":390,"steps":[{"action":"fits"}]},
    {"requirement":"Review typography","steps":[]}
  ]
}
```

Run `python realitycheck.py plan.json`. Exit code 0 requires every check to pass. Running without a path starts MCP. Tool name is `verify`, arguments are `{"plan": …}`.

Each check starts in a fresh browser context at the plan URL. Use CSS selectors with click, fill (value), visible and text (exact trimmed visible inner text). End with visible, text or fits. Fits measures horizontal document overflow only. Width defaults to 1280, height is 800. Missing final assertions stay unverified. Server-side state persists across checks.

## Limits and privacy

Use trusted, disposable local apps and synthetic data only. Clicks can change data. HTTP localhost or 127.0.0.1 with an explicit port is required. Cross-origin HTTP resources and WebSockets are blocked, so some dev apps may behave differently. This is not a sandbox. Screenshots and reports can contain private information. They stay in temporary folders until cleaned up. The agent receives result metadata under your client's normal data settings. Review before sharing.

The skill guides the agent. It cannot force a complete checklist or prevent unsupported claims. A pass applies only to the supplied assertions. No background hooks, cloud registration or automatic commits.

## License

MIT License

Copyright (c) 2026 Crock1337

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

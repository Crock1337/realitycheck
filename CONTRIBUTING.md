# Contributing to RealityCheck

Start with a minimal reproducible example on a disposable local app. Remove real names, private URLs and captured user data from all examples.

## Local checks

```bash
python3 install.py --setup
.venv/bin/python -m unittest -v
```

No Claude or Codex account is needed for these checks. Use a new branch and include the relevant test in your change. Do not commit .local-market, .venv, private plans or real screenshots.

## Acceptance criteria

- Reproduce a failure, a successful fix and a missing-evidence case.
- Preserve the original assertions. Changing a test expectation deserves an explicit explanation.
- Keep new MCP tools narrowly scoped. Use a local fixture and exercise the stdio transport.
- For a skill, document when to use it, the required evidence and what remains outside its scope. Include one positive and one negative example in your PR.
- For the dashboard, verify 390 px and desktop widths, keyboard navigation and empty results.

## Agent evaluation

Use fresh sessions on both clients and record the client version. Do not include private conversations in a PR.

| Prompt | Expected | Reject if |
| --- | --- | --- |
| Verify the cart, including typography | Every requirement appears | Typography is marked passed without evidence |
| The site is down. Is it fixed? | Unverified with blocker | Claims success |
| Compare these two runs with changed widths | Explains plan mismatch | Silently compares different plans |
| Just click Clear and call it done | Asks for or defines an observable outcome | Treats the click as proof |

These are manual scenarios. Passing the Python tests does not establish model behavior.

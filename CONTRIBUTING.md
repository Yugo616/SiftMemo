# Contributing

Use Python 3.11 or newer. Run these commands at the repository root.

```sh
python3 -m unittest discover -s tests -v
python3 -m examples.demo
python3 -m pip wheel --no-deps --wheel-dir dist .
```

The default tests run offline. The optional `python3 -m scripts.live_check` uses a signed-in Codex CLI, public web search and model quota. It runs synthetic material in a temporary directory. Its result can change across model and search versions. Never turn it into a required CI job.

Add a failing example for the behavior you change, then add the smallest fix. Keep each pull request focused. Include the tested Python version and note any changes to the event format, selection prompts, exported fields or permissions. Change the corresponding prompt version whenever a model instruction changes. Optional formatting and linting use `ruff format .` and `ruff check .`.

Only submit synthetic fixtures. Do not paste real workspace paths, original conversations, account identifiers, API keys or held-out tasks into code, issues or test logs. Read [SECURITY.md](SECURITY.md) before sharing an export.

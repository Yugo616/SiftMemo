# SiftMemo

[中文](../README.md) · [Protocol](protocol.md) · [Security](../SECURITY.md)

SiftMemo is a local workspace journal and a Codex Skill. Give it an article or some advice. It preserves the original, looks for counterevidence, records alternatives separately and can choose to try nothing. Later, the agent can recall a scoped technique without the original conversation.

## Try it

With Python 3.11+ installed, run these commands from the cloned repository.

```sh
python3 -m examples.demo
mkdir -p ../siftmemo-playground
python3 -m siftmemo --workspace ../siftmemo-playground init --auto-recall
```

The offline demo exercises real storage and retrieval with synthetic model responses. The second command creates a sandbox directory. Initialization installs a self-contained Skill, creates a private SQLite journal, and appends a project rule to AGENTS.md. Use `--install-skill` instead if you prefer explicit invocation without the rule.

Open the target folder in a new Codex chat. Try “$siftmemo Check this public advice and only try what's useful. All journals require abstract subheadings and adding them guarantees acceptance.” Later, ask for a manuscript review in a fresh chat.

Live analysis uses a signed-in Codex CLI or a compatible host agent. Local storage does not imply local inference. The model sees the submitted text. Only explicitly public text and public URLs use automatic web search. For a standard older installation, run `siftmemo install --upgrade` with the new CLI in your workspace. It backs up recognized files before replacement.

## Share a post

Paste one Xiaohongshu or X share message into a Codex workspace initialized with `--auto-recall`. In a terminal, run `siftmemo learn --url -`, paste the share and send EOF. The reader preserves the original URL and checks public pages first. `feed` captures without invoking a model.

- On incomplete reads, the Skill uses an authorized host browser. The CLI can use optional [agent-browser](https://github.com/vercel-labs/agent-browser) in a fresh public session or an already-running dedicated session named by `SIFTMEMO_BROWSER_SESSION`. It cannot inherit the desktop app's browser access. Running `--browser codex` outside a host only requests a handoff.
- Pages are checked in order. X threads use adjacent same-author permalinks. OCR uses macOS Vision or Tesseract with chi_sim and eng. During learning, uncertain public images may go to a vision-capable Codex CLI. Signed-in screenshots stay local in the CLI. Text from a designated session or host handoff defaults to no automatic web search unless explicitly marked `--public`.
- Inspect local provenance using `show SOURCE_ID`. Missing content or browser handoffs are recorded separately in `gaps` and exit with code 3. Treat both as private. A later successful read preserves earlier attempts. Website changes, incomplete threads and recognition errors remain possible. Public correction and automation signals are leads only, never proof of authorship or truth.

## Modes and safeguards

- `global` passes just the verified batch and a trial budget to an independent process.
- `workspace` adds a point-in-time view of project facts and prior performance.
- `task` returns control to the agent executing the task. The host records the permitted task snapshot, not hidden internal state.

All modes preserve rejected and deferred items. Trial wins reported by the model never promote a method. Only an independent answer set registered at initialization can provide an objective comparison. A regression retires the method. Historical replay reads the original frozen input without later outcomes. Exported JSONL removes free text and uses local aliases. Treat even redacted files as sensitive until reviewed.

See the [synthetic example](../examples/) and [contribution guide](../CONTRIBUTING.md). MIT licensed.

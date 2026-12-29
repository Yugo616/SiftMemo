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

Live analysis uses a signed-in Codex CLI or a compatible host agent. Local storage does not imply local inference. The model sees the submitted text. Only explicitly public text and public URLs use automatic web search. Dynamic sites may require an authorized browser or pasted text.

## Modes and safeguards

- `global` passes just the verified batch and a trial budget to an independent process.
- `workspace` adds a point-in-time view of project facts and prior performance.
- `task` returns control to the agent executing the task. The host records the permitted task snapshot, not hidden internal state.

All modes preserve rejected and deferred items. Trial wins reported by the model never promote a method. Only an independent answer set registered at initialization can provide an objective comparison. A regression retires the method. Historical replay reads the original frozen input without later outcomes. Exported JSONL removes free text and uses local aliases. Treat even redacted files as sensitive until reviewed.

See the [synthetic example](../examples/) and [contribution guide](../CONTRIBUTING.md). MIT licensed.

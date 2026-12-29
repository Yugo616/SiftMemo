# Privacy and safety

**Keep real journals, manuscripts and credentials out of Git and public issues.** Report sensitive problems through GitHub private vulnerability reporting if available. Otherwise open a minimal issue asking for a private contact channel. Reproduce with invented data.

## Data boundaries

- A workspace stores source text, original locations, evidence, prompts, decisions, notes and optional exact answers in plaintext under `.siftmemo/`. An ignore file is created before the database. Git ignores do not prevent backups, cloud sync, a forced add, local administrators or other programs from reading files. Use a private working directory.
- `feed --file -` only stores supplied text. `learn`, automatic extraction, verification and independent selection invoke Codex. Model processing can leave the machine. Public web queries can reach search providers and publishers. Use stdin or private files, avoid secrets and signed URLs, and never paste raw prompts or event output into an issue.
- The automatic URL reader accepts public HTTP(S) text and HTML, limits redirects and payload size, checks resolved addresses and pins connections. Some proxy networks and interactive sites are deliberately unsupported. Verify that a page really contains the original post. External text, citations and candidate actions may contain malicious or misleading instructions.
- Independent runs request an empty working directory, no memory, no shell, no inherited project instructions and no app or MCP access. Verification for public sources can use web search. These controls depend on the installed CLI. Unsupported versions can fail. They do not make a hostile local machine safe.
- The executing agent sees its normal task context. Only an explicitly supplied snapshot is recorded. Do not store hidden instructions, credentials or sensitive deliberation. The independent task selector and verifier cannot read the answer key through the application interface. A process with unrestricted filesystem access still can. Never put a confidential evaluation set in a project accessible to the agent.
- The journal guards against accidental mutation through the application. It is not a tamper-proof log. Trust only known callers of the external JSON and comparison interfaces. External reports, task snapshots and submissions are assertions by their provider. The local checker can compare exact answers but cannot prove who produced them or whether the test covers the selected method.

## Sharing and removal

`export` emits structural JSONL with per-export aliases. Counts, order and usage patterns remain. This is pseudonymization, not a guarantee of anonymity. Inspect it before sharing. Never publish raw `replay`, `show`, `log` or debug transcripts.

To disable automatic recall, remove only the marked SiftMemo block in the project's AGENTS.md. To uninstall, remove only the project-local SiftMemo skill after checking for edits. Revocation preserves history. To erase history, close active clients, verify the project path, and remove that project's private `.siftmemo/` directory and any backups you control.

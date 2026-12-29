"""CLI for the Skill and other local clients. stdout is JSON, or JSONL for export."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .install import install
from .journal import Journal, dump, initialize
from .reader import read_url
from .recall import match
from .redact import redact
from .selection import MODES, require, text
from .workflow import analysis_prompt, analyze, commit_answer, run_request, screen


def parser():
    cli = argparse.ArgumentParser(prog="siftmemo", description=__doc__)
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("--workspace", type=Path, default=Path.cwd(), help="One existing directory")
    commands = cli.add_subparsers(dest="cmd", required=True)

    def add(name, desc, *args):
        p = commands.add_parser(name, help=desc, description=desc)
        for arg in args:
            p.add_argument(arg)
        return p

    def mode(p):
        p.add_argument("--mode", choices=MODES)
        p.add_argument("--budget", type=int, help="Maximum trials, including zero")

    def selection(p):
        mode(p)
        p.add_argument(
            "--context", help='Task mode only: JSON file {"task":"visible task snapshot"}'
        )

    def source(p):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--url", help="Read a public static HTTP(S) document")
        g.add_argument("--file", help="Read UTF-8 text from PATH or - for stdin")
        g.add_argument("--text", help="Short public example. Use stdin for private material.")
        p.add_argument("--origin", help="Attribution for pasted text")
        p.add_argument(
            "--public", action="store_true", help="Allow web searches on pasted material"
        )

    def reply(p):
        p.add_argument("--model", help="Codex CLI model")
        p.add_argument(
            "--response", help="Validated external JSON response from PATH or - for stdin"
        )

    p = add("init", "Initialize a private journal in the selected workspace")
    mode(p)
    p.add_argument("--facts", help="JSON array of objective facts")
    p.add_argument("--reference", help="Optional pre-registered independent exact-answer JSON")
    p.add_argument("--install-skill", action="store_true")
    p.add_argument(
        "--auto-recall", action="store_true", help="Install and append a project AGENTS.md rule"
    )
    p = add("install", "Install the bundled Skill in an initialized workspace")
    p.add_argument("--auto-recall", action="store_true")
    source(add("feed", "Read and save a source locally, without model calls"))
    p = add("learn", "Read, research, select and start trials; task mode pauses for its own agent")
    source(p)
    selection(p)
    p.add_argument("--model")
    add("prompt", "Inspect the next extraction or verification prompt", "id")
    reply(add("extract", "Split a source into quoted candidates", "id"))
    reply(add("verify", "Check all extracted candidates, including any alternatives", "id"))
    selection(add("prepare", "Freeze the allowed view of a verified batch", "id"))
    p = add("select", "Select from a verified batch without changing memory by default", "id")
    selection(p)
    p.add_argument("--model")
    p.add_argument("--apply", action="store_true")
    p = add("decide", "Answer a frozen request", "id")
    reply(p)
    p.add_argument("--apply", action="store_true")
    add("apply", "Start trials from one decision", "id")
    p = add("recall", "Find relevant trials or active methods; [] is valid")
    p.add_argument("--task", required=True, help="Brief task or - for stdin")
    p.add_argument("--limit", type=int, default=3)
    p = add("outcome", "Record a non-promoting observation", "memory")
    p.add_argument("--result", choices=("win", "loss", "tie", "unknown"), required=True)
    p.add_argument("--note", required=True)
    add("compare", "Compare submitted outputs with a registered reference", "memory", "file")
    add("revoke", "Withdraw a method without erasing history", "memory").add_argument(
        "--note", required=True
    )
    add("show", "Read one local event, including private fields", "id")
    add("log", "List local event identifiers")
    add("config", "Read the default mode and budget")
    add("replay", "Read a decision and its input at that time", "id")
    add("export", "Emit structural, pseudonymized JSONL on stdout")
    return cli


def _read(path):
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")


def _json(path):
    return json.loads(_read(path)) if path is not None else None


def _answer(path):
    if path is None:
        return None, None
    record = _json(path)
    require(isinstance(record, dict), "Expected a response object")
    return record, record.pop("usage", None)


def _source(log, a):
    if a.url is not None:
        return log.source(read_url(a.url), a.url, "public")
    return log.source(
        _read(a.file) if a.file is not None else a.text,
        a.origin or "pasted",
        "public" if a.public else "private",
    )


def _choose(log, a):
    mode = a.mode or log.settings["mode"]
    budget = a.budget if a.budget is not None else log.settings["budget"]
    require(a.context != "-" or getattr(a, "file", None) != "-", "Stdin can only be used once")
    require(budget >= 0, "Budget must be non-negative")
    context = _json(a.context) if a.context is not None else {}
    require(
        isinstance(context, dict) and set(context) == ({"task"} if mode == "task" else set()),
        'Only task mode takes --context, a JSON object with one "task" string',
    )
    require(mode != "task" or text(context["task"]), "Need a nonempty task snapshot")
    if a.cmd == "learn":
        ids = {"source": _source(log, a)}
        try:
            ids["extract"] = analyze(log, ids["source"], model=a.model)
            ids["verify"] = analyze(log, ids["extract"], model=a.model)
        except ValueError as exc:
            raise ValueError(f"{exc} Saved stages: {dump(ids)}") from exc
        batch = ids["verify"]
    else:
        ids, batch = {}, a.id
    return ids | screen(
        log,
        batch,
        mode=mode,
        budget=budget,
        task=context.get("task"),
        model=getattr(a, "model", None),
        prepare_only=a.cmd == "prepare",
    )


def dispatch(log, a):
    cmd = a.cmd
    if cmd == "install":
        install(a.workspace, auto_recall=a.auto_recall)
        return {"installed": True, "auto_recall": a.auto_recall}
    if cmd == "feed":
        return {"source": _source(log, a)}
    if cmd == "log":
        return [{k: v for k, v in e.items() if k != "data"} for e in log.events()]
    if cmd == "config":
        return {k: log.settings[k] for k in ("mode", "budget")}
    if cmd == "show":
        return log.get(a.id)
    if cmd == "prompt":
        prompt, search = analysis_prompt(log, log.get(a.id))
        return {"prompt": prompt, "search": search}
    if cmd == "replay":
        return log.replay(a.id)
    if cmd == "recall":
        task = _read("-") if a.task == "-" else a.task
        return match(task, log.memories(), limit=a.limit)
    if cmd == "export":
        for event in redact(log.events()):
            print(dump(event))
        return None
    if cmd in ("outcome", "revoke", "compare"):
        decision, _, key = a.memory.partition(":")
        require(key, "Expected a memory ID in decision:key form")
        if cmd == "compare":
            uid = log.compare(decision, key, _json(a.file))
        elif cmd == "outcome":
            uid = log.outcome(decision, key, a.result, a.note)
        else:
            uid = log.revoke(decision, key, a.note)
        receipt = log.get(uid)
        receipt["data"].pop("submission", None)
        return receipt
    if cmd == "apply":
        return {"apply": log.apply(a.id)}
    if cmd in ("extract", "verify", "decide"):
        response, usage = _answer(a.response)
        if cmd != "decide":
            log.get(a.id, "source" if cmd == "extract" else "extract")
            return {cmd: analyze(log, a.id, response=response, model=a.model, usage=usage)}
        decision = (
            run_request(log, a.id, a.model)
            if response is None
            else commit_answer(log, a.id, response, usage)
        )
        result = {"decision": decision}
    else:
        result = _choose(log, a)
    if "decision" in result:
        if cmd == "learn" or a.apply:
            result["apply"] = log.apply(result["decision"])
        result.update(log.get(result["decision"])["data"])
    return result


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        if a.cmd == "init":
            initialize(
                a.workspace,
                mode=a.mode or "global",
                budget=1 if a.budget is None else a.budget,
                facts=_json(a.facts),
                reference=_json(a.reference),
            )
            if a.install_skill or a.auto_recall:
                try:
                    install(a.workspace, auto_recall=a.auto_recall)
                except (ValueError, OSError) as exc:
                    raise ValueError(
                        f"Journal initialized. Resolve the conflict and retry install: {exc}"
                    ) from exc
            value = {"initialized": True, "installed": a.install_skill or a.auto_recall}
        else:
            readonly = a.cmd in (
                "prompt",
                "show",
                "log",
                "replay",
                "export",
                "recall",
                "install",
                "config",
            )
            with Journal(a.workspace, readonly=readonly) as log:
                value = dispatch(log, a)
        if value is not None:
            print(dump(value))
        return 0
    except (OSError, ValueError, sqlite3.Error, RecursionError, OverflowError) as exc:
        print(f"siftmemo: {exc}", file=sys.stderr)
        return 2

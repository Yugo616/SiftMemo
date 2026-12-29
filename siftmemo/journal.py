"""One append-only SQLite journal per explicitly selected workspace."""

import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import selection
from .selection import MODES, require, text

SCHEMA = """
CREATE TABLE settings (config TEXT NOT NULL, reference TEXT);
CREATE TABLE events (
    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
    parent TEXT REFERENCES events(id), at TEXT NOT NULL, data TEXT NOT NULL
);
CREATE UNIQUE INDEX once_per_parent ON events(kind, parent) WHERE kind IN ('decision','apply');
CREATE INDEX by_kind ON events(kind);
CREATE TRIGGER immutable_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'Events are immutable'); END;
CREATE TRIGGER immutable_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'Events are immutable'); END;
PRAGMA user_version=1;
"""


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def usage_record(usage=None):
    metrics = ("input_tokens", "output_tokens", "cached_tokens", "cost_usd", "seconds", "searches")
    usage = {} if usage is None else usage
    require(
        isinstance(usage, dict) and not set(usage).difference(metrics, ["model"]),
        "Bad usage fields",
    )
    model = usage.get("model", "unknown")
    require(text(model), "Model name required")
    result = {"model": model}
    for metric in metrics:
        value = usage.get(metric)
        types = (float, int) if metric in ("seconds", "cost_usd") else (int,)
        require(
            value is None or (type(value) in types and math.isfinite(value) and value >= 0),
            "Bad usage value",
        )
        result[metric] = value
    return result


def _path(root):
    folder = Path(root).resolve(strict=True) / ".siftmemo"
    path = folder / "memory.sqlite3"
    require(not folder.is_symlink() and not path.is_symlink(), "Refusing linked workspace state")
    return path


def _check_ignore(folder):
    ignore = folder / ".gitignore"
    require(
        not ignore.is_symlink()
        and ignore.is_file()
        and ignore.read_text(encoding="utf-8").strip() == "*",
        "Unsafe .siftmemo/.gitignore",
    )


def initialize(root, *, mode="global", budget=1, facts=None, reference=None):
    facts = [] if facts is None else facts
    require(mode in MODES and type(budget) is int and budget >= 0, "Invalid default mode or budget")
    require(
        isinstance(facts, list) and all(map(text, facts)), "Expected an array of workspace facts"
    )
    if reference is not None:
        from .reference import validate_reference

        validate_reference(reference)
    path = _path(root)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    ignore = path.parent / ".gitignore"
    if not ignore.exists():
        with ignore.open("x") as f:
            f.write("*\n")
    _check_ignore(path.parent)
    require(not path.exists(), "Workspace already initialized")
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO settings VALUES (?,?)",
            (dump(dict(mode=mode, budget=budget, facts=facts)), dump(reference)),
        )


def _row(record):
    event = dict(record)
    event["data"] = json.loads(event["data"])
    return event


class Journal:
    def __init__(self, root, *, readonly=False):
        path = _path(root)
        require(path.is_file(), "Run init in this workspace first")
        require(path.stat().st_nlink == 1, "Refusing a shared database")
        if not readonly:
            _check_ignore(path.parent)
        self.readonly = readonly
        self.db = sqlite3.connect(
            path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        if readonly:
            self.db.execute("PRAGMA query_only = ON")
        self.settings = json.loads(self.db.execute("SELECT config FROM settings").fetchone()[0])

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def get(self, uid, kind=None):
        record = self.db.execute("SELECT * FROM events WHERE id=?", (uid,)).fetchone()
        require(
            record is not None and (kind is None or record["kind"] == kind),
            f"Unknown {kind or 'event'} ID for this workspace",
        )
        return _row(record)

    def events(self):
        return [_row(r) for r in self.db.execute("SELECT * FROM events ORDER BY seq")]

    def _append(self, kind, parent, **data):
        require(not self.readonly, "Read-only journal")
        uid = uuid4().hex
        try:
            self.db.execute(
                "INSERT INTO events(id,kind,parent,at,data) VALUES (?,?,?,?,?)",
                (uid, kind, parent, datetime.now(timezone.utc).isoformat(), dump(data)),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Event already committed or missing parent") from exc
        return uid

    def source(self, text, origin="pasted", visibility="private", *, capture=None):
        require(
            selection.text(text) and selection.text(origin) and visibility in ("private", "public"),
            "Need readable source text, provenance and visibility",
        )
        metadata = {} if capture is None else {"capture": capture}
        return self._append(
            "source", None, text=text, origin=origin, visibility=visibility, **metadata
        )

    def extract(self, source_id, response, usage=None, version="external"):
        items = selection.extract(self.get(source_id, "source")["data"], response)
        return self._append(
            "extract", source_id, items=items, usage=usage_record(usage), prompt_version=version
        )

    def verify(self, extraction, response, usage=None, version="external"):
        batch = selection.verify(self.get(extraction, "extract")["data"]["items"], response)
        return self._append(
            "verify", extraction, **batch, usage=usage_record(usage), prompt_version=version
        )

    def prepare(self, batch_id, mode, budget, task=None, version="external", render=None):
        # Freeze before invoking the selector. No transaction spans a model call.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            batch = self.get(batch_id, "verify")
            ctx = {}
            if mode != "global":
                seq = self.db.execute("SELECT max(seq) FROM events").fetchone()[0]
                ctx = dict(
                    history=self._performance(), facts=self.settings["facts"], version=f"v1:{seq}"
                )
            packet = selection.selection_input(batch["data"], mode, budget, task=task, **ctx)
            return self._append(
                "request",
                batch_id,
                input=packet,
                prompt_version=version,
                prompt=render(packet) if render else None,
            )

    def decide(self, request, response, usage=None, *, driver="external"):
        packet = self.get(request, "request")["data"]["input"]
        choices = selection.decide(packet, response)
        return self._append(
            "decision", request, choices=choices, usage=usage_record(usage), driver=driver
        )

    def replay(self, decision):
        d = self.get(decision, "decision")
        r = self.get(d["parent"], "request")
        return {
            "id": decision,
            "at": d["at"],
            "request_id": r["id"],
            "batch_id": r["parent"],
            "prepared_at": r["at"],
            "request": r["data"],
            "decision": d["data"],
        }

    def apply(self, decision):
        self.get(decision, "decision")
        return self._append("apply", decision)

    def _state(self):
        state = {}
        for record in self.db.execute(
            "SELECT * FROM events WHERE kind IN ('apply','outcome','revoke') ORDER BY seq"
        ):
            event = _row(record)
            decision, data = event["parent"], event["data"]
            if event["kind"] == "apply":
                bundle = self.replay(decision)
                items = {i["key"]: i for i in bundle["request"]["input"]["items"]}
                for choice in bundle["decision"]["choices"]:
                    if choice["decision"] != "adopt":
                        continue
                    key = choice["key"]
                    item = items[key]
                    state[decision, key] = {
                        **{k: item[k] for k in ("action", "when", "requires", "exclude")},
                        "id": decision + ":" + key,
                        "key": key,
                        "status": "trial",
                        "change": choice["change"],
                        "observations": [],
                    }
            else:
                item = state[decision, data["key"]]
                if event["kind"] == "revoke":
                    item["status"] = "retired"
                    continue
                item["observations"].append({"signal": data["signal"], "result": data["result"]})
                if data["result"] == "loss":
                    item["status"] = "retired"
                elif data["signal"] == "reference" and data["result"] == "win":
                    item["status"] = "active"
        return state

    def _performance(self):
        return [
            {k: m[k] for k in ("action", "when", "status", "observations")}
            for m in self._state().values()
            if m["observations"] or m["status"] == "retired"
        ]

    def memories(self):
        return [v for v in self._state().values() if v["status"] != "retired"]

    def _feedback(self, decision, key, kind, **data):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            entry = self._state().get((decision, key))
            require(entry and entry["status"] != "retired", "No live trial for this key")
            return self._append(kind, decision, key=key, **data)

    def outcome(self, decision, key, result, note):
        require(text(note) and result in ("win", "loss", "tie", "unknown"), "Invalid trial outcome")
        return self._feedback(decision, key, "outcome", result=result, note=note, signal="model")

    def compare(self, decision, key, submission):
        from .reference import compare

        ref = json.loads(self.db.execute("SELECT reference FROM settings").fetchone()[0])
        require(ref is not None, "No independent reference registered at initialization")
        summary = compare(ref, submission)
        return self._feedback(
            decision,
            key,
            "outcome",
            signal="reference",
            note="exact match",
            **summary,
            submission=submission,
        )

    def revoke(self, decision, key, note):
        require(text(note), "Give a reason for withdrawal")
        return self._feedback(decision, key, "revoke", note=note)

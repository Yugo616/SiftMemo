"""Export structural replay data only. Raw observations stay in the workspace."""

import math
from collections import defaultdict

_METRICS = ("input_tokens", "output_tokens", "cached_tokens", "cost_usd", "seconds", "searches")


def _number(value):
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def _label(value, *allowed):
    return value if type(value) is str and value in allowed else None


def _context(context, alias):
    out = {}
    if "version" in context:
        out["version"] = alias("context", context["version"])
    if "facts" in context:
        out["fact_count"] = len(context["facts"])
    if "history" in context:
        out["history_count"] = len(context["history"])
    if "task" in context:
        out["has_task"] = bool(context["task"])
    return out


def _items(items, key, alias, *, verified):
    result = []
    for item in items:
        row = {
            "key": key(item["key"]),
            "alternative_to": key(item.get("alternative_to")),
            "risk": _label(item.get("risk"), "low", "high"),
        }
        if verified:
            check = item["check"]
            row["check"] = {
                "key": key(check["key"]),
                "verdict": _label(check["verdict"], "supported", "unknown", "mixed", "refuted"),
                "evidence": [
                    {
                        "origin": alias("origin", e["origin"]),
                        "stance": _label(e["stance"], "support", "oppose", "scope"),
                    }
                    for e in check["evidence"]
                ],
            }
        result.append(row)
    return result


def _data(kind, data, key, alias):
    if kind == "source":
        return {"visibility": _label(data["visibility"], "public", "private")}
    if kind in ("extract", "verify"):
        out = {"items": _items(data["items"], key, alias, verified=kind == "verify")}
        if kind == "verify":
            out["query_count"] = len(data["queries"])
    elif kind == "request":
        packet = data["input"]
        out = {
            "input": {
                "items": _items(packet["items"], key, alias, verified=True),
                "budget": _number(packet["budget"]),
                "mode": _label(packet["mode"], "global", "workspace", "task"),
                "context": _context(packet["context"], alias),
            }
        }
    elif kind == "decision":
        out = {
            "choices": [
                {
                    "key": key(c["key"]),
                    "rank": _number(c["rank"]),
                    "decision": _label(c["decision"], "adopt", "defer", "reject"),
                }
                for c in data["choices"]
            ]
        }
    elif kind == "apply":
        return {}
    elif kind == "outcome":
        return {
            "key": key(data["key"]),
            "signal": _label(data["signal"], "model", "reference"),
            "result": _label(data["result"], "win", "loss", "tie", "unknown"),
        }
    elif kind == "revoke":
        return {"key": key(data["key"])}
    else:
        raise ValueError("未识别的事件类型，无法安全导出")

    if kind in ("extract", "verify", "request"):
        out["prompt_version"] = alias("prompt", data.get("prompt_version"))
    if kind in ("extract", "verify", "decision") and data.get("usage") is not None:
        usage = data["usage"]
        out["usage"] = {name: _number(usage.get(name)) for name in _METRICS}
        out["usage"]["model"] = alias("model", usage.get("model"))
    return out


def redact(events: list[dict]) -> list[dict]:
    """Project chronological events onto a fixed schema with export-local aliases."""
    names = defaultdict(dict)

    def alias(category, value, scope=None):
        if not isinstance(value, str):
            return None
        table = names[category]
        # The separator is outside the alphabet accepted for raw candidate keys.
        return table.setdefault((scope, value), f"{category}:{len(table) + 1}")

    scopes = {}
    output = []
    for event in events:
        kind, event_id, parent = event["kind"], event["id"], event["parent"]
        # Originals belong to their extraction. New alternatives belong only
        # to the verification that introduced them, even on a sibling retry.
        scope = scopes.get(parent, {})
        if kind in ("extract", "verify"):
            scope = {
                item["key"]: scope.get(item["key"], event_id)
                for item in event["data"]["items"]
                if isinstance(item["key"], str)
            }
        scopes[event_id] = scope

        def key(value, scope=scope, event_id=event_id):
            return (
                alias("item", value, scope.get(value, event_id)) if isinstance(value, str) else None
            )

        output.append(
            {
                "seq": _number(event["seq"]),
                "id": alias("event", event_id),
                "parent": alias("event", parent),
                "kind": kind,
                "data": _data(kind, event["data"], key, alias),
            }
        )
    return output

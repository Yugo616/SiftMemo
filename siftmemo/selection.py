"""Pure boundary between untrusted research, context projection and selection."""

import re
from copy import deepcopy
from urllib.parse import urlsplit

MODES = ("global", "workspace", "task")


def require(valid, error):
    if not valid:
        raise ValueError(error)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def fields(obj, names):
    required = set(names.split())
    require(
        isinstance(obj, dict) and set(obj) == required, f"Expected exactly these fields: {names}"
    )


def array(value):
    require(isinstance(value, list), "Expected a JSON array")
    return value


def _candidate(item, seen, original, parents=None):
    fields(item, "key claim quote action when requires exclude risk alternative_to")
    key = item["key"]
    require(
        text(key) and re.fullmatch(r"[A-Za-z0-9_-]+", key) and key not in seen,
        "Duplicate or invalid candidate key",
    )
    seen.add(key)
    require(
        text(item["claim"]) and all(isinstance(item[k], str) for k in ("action", "when", "quote")),
        "Invalid claim, quote, action or condition",
    )
    require(item["risk"] in ("low", "high"), "Invalid risk")
    for group in array(item["requires"]):
        require(array(group) and all(map(text, group)), "Empty trigger")
    require(all(map(text, array(item["exclude"]))), "Invalid exclusion")
    if parents is None:
        require(
            item["alternative_to"] is None and text(item["quote"]) and item["quote"] in original,
            "Original claims need a verbatim excerpt from the supplied source",
        )
    else:
        require(
            item["quote"] == ""
            and text(item["alternative_to"])
            and item["alternative_to"] in parents,
            "Alternatives must point to an original and cannot impersonate a quote",
        )


def extract(source, response):
    fields(response, "items")
    seen = set()
    for item in array(response["items"]):
        _candidate(item, seen, source["text"])
    return deepcopy(response["items"])


def verify(originals, response):
    """Bind independent per-claim reports. A citation is not proof of effectiveness."""
    fields(response, "alternatives checks queries")
    parents = {item["key"] for item in originals}
    keys = parents.copy()
    for item in array(response["alternatives"]):
        _candidate(item, keys, None, parents)
    checks = {}
    for check in array(response["checks"]):
        fields(check, "key verdict note evidence")
        key = check["key"]
        require(text(key) and key in keys and key not in checks, "Unknown or duplicate check")
        require(
            text(check["note"])
            and check["verdict"] in ("unknown", "supported", "mixed", "refuted"),
            "Invalid check",
        )
        stances = set()
        for entry in array(check["evidence"]):
            fields(entry, "url origin stance finding")
            require(all(map(text, entry.values())), "Incomplete evidence")
            url = urlsplit(entry["url"])
            require(
                url.scheme in ("https", "http") and url.hostname and url.username is None,
                "Expected a public evidence URL without credentials",
            )
            require(entry["stance"] in ("support", "oppose", "scope"), "Invalid stance")
            stances.add(entry["stance"])
        needed = {"supported": {"support"}, "refuted": {"oppose"}, "mixed": {"support", "oppose"}}
        require(needed.get(check["verdict"], set()) <= stances, "Missing evidence for verdict")
        checks[key] = check
    require(keys == set(checks), "Keep every candidate, including unsupported ones")
    require(all(map(text, array(response["queries"]))), "Invalid queries")
    return deepcopy(
        {
            "queries": response["queries"],
            "items": [
                dict(i, check=checks[i["key"]]) for i in originals + response["alternatives"]
            ],
        }
    )


def selection_input(batch, mode, budget, *, facts=(), history=(), task=None, version=None):
    """The only input seen by the independent selector. Never pass the journal."""
    require(mode in MODES, "Unknown mode")
    require(type(budget) is int and budget >= 0, "Budget must be a non-negative integer")
    context = {}
    if mode != "global":
        context.update(facts=list(facts), history=list(history), version=version)
    if mode == "task":
        require(text(task), "Provide a snapshot of the current task context")
        context["task"] = task
    return deepcopy({"mode": mode, "budget": budget, "items": batch["items"], "context": context})


def decide(packet, response):
    """Accept an ordered, complete selection, or fail closed before committing."""
    fields(response, "choices")
    remaining = {i["key"]: i for i in packet["items"]}
    result = []
    budget = packet["budget"]
    for rank, choice in enumerate(array(response["choices"]), start=1):
        fields(choice, "key decision reason change")
        key = choice["key"]
        require(text(key) and key in remaining, "Unknown or duplicate choice")
        item = remaining.pop(key)
        require(
            choice["decision"] in ("adopt", "defer", "reject")
            and text(choice["reason"])
            and isinstance(choice["change"], str),
            "Invalid choice",
        )
        if choice["decision"] == "adopt":
            require(
                item["risk"] == "low" and item["check"]["verdict"] != "refuted",
                "Only low-risk, non-refuted methods can enter trials",
            )
            require(
                item["requires"]
                and text(item["action"])
                and text(item["when"])
                and text(choice["change"]),
                "A trial needs scoped triggers and concrete behavior",
            )
            budget -= 1
            require(budget >= 0, "Trial budget exceeded")
        result.append(dict(choice, rank=rank))
    require(not remaining, "Return a decision for every candidate")
    return result

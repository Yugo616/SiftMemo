import copy
import json
import unittest

from siftmemo.redact import redact


def sample():
    """A branch with a separate alternative. Every untrusted string has a sentinel."""
    secret = "PRIVATE"
    usage = dict(
        model="PRIVATE/model",
        input_tokens=11,
        output_tokens=6,
        cached_tokens=2,
        cost_usd=0.003,
        seconds=2.3,
        searches=None,
        provider=secret,
    )
    original = dict(
        key="PRIVATE-key",
        claim=secret,
        quote=secret,
        risk="high",
        action=secret,
        when=secret,
        requires=[[secret]],
        exclude=[secret],
        alternative_to=None,
    )
    other = dict(original, key="PRIVATE-alt", quote="", alternative_to=original["key"], risk="low")
    evidence = dict(
        url="https://PRIVATE/?token=PRIVATE", origin=secret, stance="oppose", finding=secret
    )
    check = dict(key=original["key"], verdict="refuted", note=secret, evidence=[evidence])
    items = [
        dict(original, check=check),
        dict(other, check=dict(check, key=other["key"], verdict="unknown", evidence=[])),
    ]
    context = dict(
        version=secret, facts=[secret], history=[{"PRIVATE": secret}], task="/synthetic/PRIVATE"
    )
    events = []

    def add(kind, parent=None, **data):
        seq = len(events) + 1
        events.append(
            dict(
                seq=seq,
                kind=kind,
                id=f"PRIVATE-{seq}",
                at=secret,
                extras=secret,
                parent=f"PRIVATE-{parent}" if parent else None,
                data=dict(data, PRIVATE=secret),
            )
        )

    add("source", origin=secret, text=secret, visibility="private")
    add("extract", 1, items=[original], usage=usage, prompt_version="PRIVATE/instructions")
    add("verify", 2, items=items, queries=[secret], usage=usage, prompt_version="PRIVATE/review")
    add(
        "request",
        3,
        input=dict(items=items, mode="task", budget=2, context=context),
        prompt_version=secret,
    )
    add(
        "decision",
        4,
        choices=[
            dict(key=other["key"], rank=1, decision="adopt", reason=secret, change=secret),
            dict(key=original["key"], rank=2, decision="reject", reason=secret, change=secret),
        ],
        usage=usage,
    )
    add("apply", 5)
    add("outcome", 5, key=other["key"], signal="reference", result="win", note=secret)
    add("revoke", 5, key=other["key"], note=secret)
    return events


class RedactTest(unittest.TestCase):
    def test_only_known_structured_data_survives_without_mutating_input(self):
        events = sample()
        before = copy.deepcopy(events)
        safe = redact(events)
        self.assertEqual(events, before)
        self.assertNotIn("PRIVATE", json.dumps(safe))
        self.assertEqual([e["seq"] for e in safe], list(range(1, 9)))
        self.assertEqual([e["kind"] for e in safe], [e["kind"] for e in events])
        self.assertEqual(len({e["id"] for e in safe}), len(events))
        self.assertIsNone(safe[0]["parent"])
        self.assertEqual(safe[-1]["parent"], safe[4]["id"])
        source, extract, review, request, decision, apply, result, revoke = [
            e["data"] for e in safe
        ]
        self.assertEqual(source["visibility"], "private")
        self.assertNotIn("check", extract["items"][0])
        first = extract["items"][0]["key"]
        second = review["items"][1]["key"]
        self.assertNotEqual(first, second)
        self.assertEqual(review["items"][1]["alternative_to"], first)
        self.assertEqual(review["items"][0]["risk"], "high")
        check = review["items"][0]["check"]
        self.assertEqual(check["verdict"], "refuted")
        self.assertEqual(check["evidence"][0]["stance"], "oppose")
        self.assertEqual(request["input"]["items"], review["items"])
        self.assertEqual(request["input"]["mode"], "task")
        self.assertEqual(request["input"]["budget"], 2)
        self.assertEqual([row["key"] for row in decision["choices"]], [second, first])
        self.assertEqual([row["rank"] for row in decision["choices"]], [1, 2])
        self.assertEqual(decision["choices"][1]["decision"], "reject")
        self.assertEqual(decision["usage"]["model"], extract["usage"]["model"])
        self.assertNotEqual(extract["prompt_version"], review["prompt_version"])
        self.assertEqual(decision["usage"]["cost_usd"], 0.003)
        self.assertIsNone(decision["usage"]["searches"])
        self.assertEqual(apply, {})
        self.assertEqual(result, dict(key=second, signal="reference", result="win"))
        self.assertEqual(revoke, dict(key=second))
        self.assertEqual(redact(events[:5]), safe[:5])

    def test_keys_do_not_collide_across_batches(self):
        events = sample()[:2]
        events[1]["data"]["items"][0]["key"] = "item-1"
        again = dict(events[1], seq=3, id="PRIVATE-another-extraction")
        safe = redact(events + [again])
        self.assertNotEqual(safe[1]["data"]["items"][0]["key"], safe[2]["data"]["items"][0]["key"])
        self.assertNotIn("item-1", json.dumps(safe))

    def test_reverification_reuses_original_but_not_alternative_aliases(self):
        events = sample()
        retry = sample()[2:]
        retry[0]["data"]["items"][1]["claim"] = "PRIVATE different alternative"
        ids = {e["id"]: "retry-" + e["id"] for e in retry}
        for event in retry:
            event.update(id=ids[event["id"]], parent=ids.get(event["parent"], event["parent"]))
        # Finish the older branch last so a shared mutable scope cannot pass.
        mixed = events[:3] + retry + events[3:]
        for seq, event in enumerate(mixed, 1):
            event["seq"] = seq
        safe = redact(mixed)
        self.assertNotIn("PRIVATE", json.dumps(safe))
        original = safe[1]["data"]["items"][0]["key"]
        first, second = safe[2]["data"]["items"], safe[3]["data"]["items"]
        self.assertNotEqual(first[1]["key"], second[1]["key"])
        for items, branch in ((first, safe[-5:]), (second, safe[4:9])):
            request, decision, _, outcome, revoke = [event["data"] for event in branch]
            alt = items[1]["key"]
            self.assertEqual(items[0]["key"], original)
            self.assertEqual(items[1]["alternative_to"], original)
            self.assertEqual(items[1]["check"]["key"], alt)
            self.assertEqual(request["input"]["items"], items)
            self.assertEqual([c["key"] for c in decision["choices"]], [alt, original])
            self.assertEqual(outcome["key"], alt)
            self.assertEqual(revoke["key"], alt)

    def test_unknown_types_do_not_enter_an_anonymized_export(self):
        with self.assertRaises(ValueError) as error:
            redact([dict(sample()[0], kind="PRIVATE-handler")])
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_typed_fields_cannot_smuggle_text_numbers_or_unsupported_labels(self):
        events = sample()
        events[0]["data"]["visibility"] = "PRIVATE"
        events[2]["data"]["items"][0]["check"]["verdict"] = "PRIVATE"
        events[3]["data"]["input"]["budget"] = {"token": "PRIVATE"}
        events[4]["data"]["choices"][0].update(rank="PRIVATE", decision="PRIVATE")
        events[4]["data"]["usage"].update(input_tokens="PRIVATE", seconds=float("inf"))
        events[6]["data"].update(signal="PRIVATE", result="PRIVATE")
        self.assertNotIn("PRIVATE", json.dumps(redact(events), allow_nan=False))

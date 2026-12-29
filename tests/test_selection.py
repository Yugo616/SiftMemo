"""Selector contracts. Input isolation and abstention are observable at the boundary."""

import json
import unittest

from siftmemo.selection import decide, extract, selection_input, verify


def source():
    return {"text": "Use a short label. Be clear.", "origin": "synthetic", "visibility": "public"}


def item(key="a", **changes):
    return dict(
        {
            "key": key,
            "claim": "Use a short label.",
            "quote": "Use a short label.",
            "action": "Shorten the label",
            "when": "Legend overlaps",
            "requires": [["legend"], ["overlap"]],
            "exclude": [],
            "risk": "low",
            "alternative_to": None,
        },
        **changes,
    )


def review(key="a", **changes):
    return dict({"key": key, "verdict": "unknown", "note": "No source", "evidence": []}, **changes)


def batch(*items):
    items = list(items) or [item()]
    raw = extract(source(), {"items": items})
    return verify(
        raw, {"alternatives": [], "checks": [review(i["key"]) for i in items], "queries": []}
    )


def pick(key="a", decision="adopt", **changes):
    return dict(
        {"key": key, "decision": decision, "reason": "Test overflow", "change": "Wrap the legend"},
        **changes,
    )


class SelectorTest(unittest.TestCase):
    def test_no_quote_fabrication_or_missing_verdict(self):
        with self.assertRaises(ValueError):
            extract(source(), {"items": [item(quote="They said nothing")]})
        with self.assertRaises(ValueError):
            verify([item()], {"alternatives": [], "checks": [], "queries": []})
        self.assertEqual(verify([], {"alternatives": [], "checks": [], "queries": []})["items"], [])

    def test_distinct_alternative_has_own_evidence(self):
        other = item("b", claim="Wrap instead", quote="", alternative_to="a")
        evidence = dict(
            url="https://example.org/guide", stance="support", origin="Publisher", finding="wrap"
        )
        result = verify(
            [item()],
            {
                "alternatives": [other],
                "checks": [review(), review("b", verdict="supported", evidence=[evidence])],
                "queries": ["alternative"],
            },
        )
        self.assertEqual(result["items"][1]["alternative_to"], "a")
        self.assertEqual(result["items"][1]["check"]["evidence"], [evidence])
        self.assertFalse(result["items"][0]["check"]["evidence"])
        with self.assertRaises(ValueError):
            verify([], {"alternatives": [other], "checks": [review("b")], "queries": []})

    def test_no_extra_model_fields_or_fake_evidence(self):
        with self.assertRaises(ValueError):
            extract(source(), {"items": [item(future_outcome="leak")]})
        with self.assertRaises(ValueError):
            verify(
                [item()],
                {"alternatives": [], "checks": [review(verdict="supported")], "queries": []},
            )

    def test_modes_are_projections_not_post_hoc_labels(self):
        data = batch()
        facts, history = ["PROJ"], [{"wins": 1}]
        args = dict(facts=facts, history=history, task="PRIVATE_DRAFT", version="private_version")
        views = [selection_input(data, m, 2, **args) for m in ("global", "workspace", "task")]
        self.assertNotIn("PROJ", json.dumps(views[0]))
        self.assertNotIn("private_version", json.dumps(views[0]))
        self.assertNotIn("wins", json.dumps(views[0]))
        self.assertNotIn("PRIVATE_DRAFT", json.dumps(views[1]))
        self.assertEqual(views[1]["context"]["history"], history)
        self.assertEqual(views[2]["context"]["task"], "PRIVATE_DRAFT")
        self.assertEqual(views[0]["items"], views[2]["items"])
        facts.clear()
        self.assertEqual(views[1]["context"]["facts"], ["PROJ"])
        with self.assertRaises(ValueError):
            selection_input(data, "task", 1)

    def test_ranking_is_total_unique_and_abstention_valid(self):
        packet = selection_input(batch(item(), item("b")), "global", 0)
        for bad in [[pick()], [pick(), pick()], [pick(), pick("b", "defer")]]:
            with self.assertRaises(ValueError):
                decide(packet, {"choices": bad})
        out = decide(packet, {"choices": [pick("b", "reject"), pick("a", "reject")]})
        self.assertEqual([(x["rank"], x["key"]) for x in out], [(1, "b"), (2, "a")])
        self.assertEqual(
            decide(selection_input(batch(), "global", 1), {"choices": [pick()]})[0]["decision"],
            "adopt",
        )

    def test_high_risk_refuted_or_unscoped_cannot_enter_trial(self):
        for changes in [dict(risk="high"), dict(requires=[]), dict(action="")]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                decide(selection_input(batch(item(**changes)), "global", 1), {"choices": [pick()]})
        packet = selection_input(batch(), "global", 1)
        packet["items"][0]["check"]["verdict"] = "refuted"
        with self.assertRaises(ValueError):
            decide(packet, {"choices": [pick()]})

import json
import tempfile
import unittest
from pathlib import Path

from test_selection import item, pick, review, source

from siftmemo.journal import Journal, initialize


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        initialize(
            self.root, facts=["project secret"], reference={"suite": "frozen", "expected": {"x": 4}}
        )

    def prepared(self, log):
        s = log.source(**source())
        x = log.extract(s, {"items": [item(), item("b")]})
        return log.verify(x, {"alternatives": [], "queries": [], "checks": [review(), review("b")]})

    def test_snapshot_without_outcomes_and_read_only(self):
        with Journal(self.root) as log:
            batch = self.prepared(log)
            r = log.prepare(batch, "workspace", 1)
            d = log.decide(
                r,
                {"choices": [pick(), pick("b", "reject")]},
                {"model": "fixture", "input_tokens": 7},
            )
            before = log.replay(d)
            self.assertEqual(log.memories(), [])
            log.apply(d)
            self.assertEqual(log.memories()[0]["status"], "trial")
            log.outcome(d, "a", "win", "future evidence")
            self.assertEqual(log.memories()[0]["status"], "trial")
            r2 = log.prepare(batch, "workspace", 0)
            self.assertTrue(log.get(r2)["data"]["input"]["context"]["history"])
            with self.assertRaises(ValueError):
                log.outcome(d, "b", "win", "rejected")
            log.revoke(d, "a", "withdrawn")
            self.assertFalse(log.memories())
            with self.assertRaises(ValueError):
                log.apply(d)
        with Journal(self.root, readonly=True) as log:
            after = log.replay(d)
            self.assertEqual(after, before)
            self.assertEqual(after["decision"]["usage"]["input_tokens"], 7)
            self.assertNotIn("future evidence", json.dumps(after))
            self.assertFalse(after["request"]["input"]["context"]["history"])
            with self.assertRaises(ValueError):
                log.apply(d)
            self.assertEqual(len(log.events()), 9)

    def test_reference_checked_and_regressions_retire(self):
        with Journal(self.root) as log:
            batch = self.prepared(log)
            r = log.prepare(batch, "global", 2)
            d = log.decide(r, {"choices": [pick(), pick("b")]})
            log.apply(d)
            with self.assertRaises(ValueError):
                log.compare(d, "a", {"suite": "forged", "baseline": {"x": 3}, "trial": {"x": 4}})
            log.compare(d, "a", {"suite": "frozen", "baseline": {"x": 3}, "trial": {"x": 4}})
            self.assertEqual(log.memories()[0]["status"], "active")
            self.assertNotIn("frozen", json.dumps(log.replay(d)))
            log.outcome(d, "a", "loss", "omission")
            self.assertEqual([m["key"] for m in log.memories()], ["b"])
            with self.assertRaises(ValueError):
                log.outcome(d, "a", "win", "zombie")

    def test_branching_is_non_mutating_and_sandboxed(self):
        with Journal(self.root) as log:
            b = self.prepared(log)
            for m in ("task", "global", "workspace"):
                req = log.prepare(b, m, 1, task="secret draft")
                d = log.decide(req, {"choices": [pick("b", "defer"), pick()]})
                packet = log.replay(d)["request"]["input"]
                self.assertEqual(len(packet["items"]), 2)
                self.assertEqual("secret draft" in json.dumps(packet), m == "task")
                self.assertEqual("project secret" in json.dumps(packet), m != "global")
                self.assertEqual(log.memories(), [])
                with self.assertRaises(ValueError):
                    log.decide(req, {"choices": [pick("b"), pick("a", "reject")]})
        other = self.root / "other"
        other.mkdir()
        with self.assertRaises(ValueError):
            with Journal(other, readonly=True):
                pass
        self.assertEqual(list(other.iterdir()), [])
        initialize(other)
        with Journal(other) as log:
            self.assertFalse(log.events())
            with self.assertRaises(ValueError):
                log.replay(d)

    def test_empty_and_all_rejected_never_create_memory(self):
        with Journal(self.root) as log:
            for items in ([], [item()]):
                s = log.source(**source())
                x = log.extract(s, {"items": items})
                b = log.verify(
                    x, dict(alternatives=[], checks=[review() for _ in items], queries=[])
                )
                r = log.prepare(b, "global", 1)
                d = log.decide(r, {"choices": [pick("a", "reject") for _ in items]})
                log.apply(d)
                self.assertFalse(log.memories())

    def test_cannot_reset_or_modify_old_events(self):
        with self.assertRaises(ValueError):
            initialize(self.root, facts=["changed"])
        with Journal(self.root) as log:
            b = self.prepared(log)
            r = log.prepare(b, "task", 1, task="pending")
            count = len(log.events())
            with self.assertRaises(ValueError):
                log.decide(r, {"choices": []})
            self.assertEqual(len(log.events()), count)
            with self.assertRaises(ValueError):
                log.source("   ", "private", "private")

    def test_hardlinked_or_unprotected_state_fails_closed(self):
        state = self.root / ".siftmemo"
        link = self.root / "copy.sqlite3"
        link.hardlink_to(state / "memory.sqlite3")
        with self.assertRaises(ValueError):
            with Journal(self.root):
                pass
        link.unlink()
        (state / ".gitignore").write_text("*\n!memory.sqlite3\n")
        with self.assertRaises(ValueError):
            with Journal(self.root):
                pass

import tempfile
import unittest
from unittest.mock import patch

from test_selection import item, pick, review, source

from siftmemo.journal import Journal, initialize
from siftmemo.workflow import analyze, commit_answer, screen


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        initialize(folder.name, facts=["LOCAL_FACT"])
        self.log = Journal(folder.name)
        self.addCleanup(self.log.db.close)
        self.source = self.log.source(**source())

    def ingest(self):
        x = analyze(self.log, self.source, response={"items": [item()]})
        return analyze(
            self.log, x, response={"alternatives": [], "checks": [review()], "queries": []}
        )

    def test_external_and_live_agents_get_same_batch(self):
        b = self.ingest()
        for mode in ("global", "workspace", "task"):
            with self.subTest(mode=mode), patch("siftmemo.workflow.ask") as service:

                def judge(prompt, mode=mode, **kwargs):
                    self.assertFalse(kwargs.get("search"))
                    self.assertNotIn("TASK_ONLY", prompt)
                    self.assertEqual("LOCAL_FACT" in prompt, mode == "workspace")
                    return {"choices": [pick()]}, {"input_tokens": 501, "model": "unit"}

                service.side_effect = judge
                result = screen(self.log, b, mode=mode, budget=1, task="TASK_ONLY")
                if mode == "task":
                    self.assertIn("TASK_ONLY", result["prompt"])
                    self.assertFalse(self.log.memories())
                    d = commit_answer(self.log, result["request"], {"choices": [pick()]})
                else:
                    d = result["decision"]
                    self.assertEqual(self.log.replay(d)["decision"]["usage"]["input_tokens"], 501)
                self.assertFalse(self.log.memories())
                self.assertEqual(self.log.replay(d)["request"]["input"]["mode"], mode)

    def test_private_no_search_and_public_unverified_cant_fake_web(self):
        private = self.log.source("Use a short label.")
        for s in [self.source, private]:
            x = self.log.extract(s, {"items": [item()]})

            def inspect(prompt, s=s, **kwargs):
                self.assertEqual(kwargs["search"], s == self.source)
                return (
                    dict(
                        alternatives=[],
                        checks=[
                            review(
                                verdict="supported",
                                evidence=[
                                    dict(
                                        url="https://example.org",
                                        finding="some",
                                        origin="test",
                                        stance="support",
                                    )
                                ],
                            )
                        ],
                        queries=["scope"],
                    ),
                    {"searches": 0},
                )

            with patch("siftmemo.workflow.ask", side_effect=inspect), self.assertRaises(ValueError):
                analyze(self.log, x)

    def test_empty_extraction_needs_no_verification_calls(self):
        x = analyze(self.log, self.source, response={"items": []})
        with patch("siftmemo.workflow.ask", side_effect=AssertionError("unnecessary model call")):
            b = analyze(self.log, x)
            d = screen(self.log, b, mode="global", budget=1)["decision"]
            self.assertEqual(self.log.replay(d)["decision"]["choices"], [])

    def test_failed_model_leaves_raw_candidates_ready_to_retry(self):
        x = self.log.extract(self.source, {"items": [item()]})
        with patch("siftmemo.workflow.ask", side_effect=ValueError), self.assertRaises(ValueError):
            analyze(self.log, x)
        self.assertEqual(self.log.get(x)["data"]["items"][0]["key"], "a")

    def test_origin_credentials_never_reach_model(self):
        from siftmemo.workflow import analysis_prompt

        origin = "https://name:PRIVATE@example.org/signed/PRIVATE?q=PRIVATE#PRIVATE"
        s = self.log.source("Use a short label.", origin, "public")
        x = self.log.extract(s, {"items": [item()]})
        for uid in (s, x):
            prompt, _ = analysis_prompt(self.log, self.log.get(uid))
            self.assertNotIn("PRIVATE", prompt)
        self.assertEqual(self.log.get(s)["data"]["origin"], origin)

    def test_frozen_selector_prompt_is_the_one_used(self):
        req = screen(self.log, self.ingest(), mode="global", budget=1, prepare_only=True)
        d = commit_answer(self.log, req["request"], {"choices": [pick()]})
        self.assertEqual(self.log.replay(d)["request"]["prompt"], req["prompt"])

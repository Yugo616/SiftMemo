import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from test_ocr import PNG, jpeg, webp

from siftmemo import backend, vision


def answer(pages):
    events = [
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": json.dumps({"pages": pages})},
        },
        {"type": "turn.completed", "usage": {"input_tokens": 16, "output_tokens": 7}},
    ]
    return subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, events)), "")


@patch("siftmemo.backend.subprocess.run")
@patch("siftmemo.ocr.transcribe_image")
class VisionTests(unittest.TestCase):
    def test_local_ocr_suffices(self, local, run):
        local.side_effect = ["一", "二"]
        rows, usage = vision.read([PNG, webp()])
        self.assertEqual(rows, [{"page": 1, "text": "一"}, {"page": 2, "text": "二"}])
        self.assertEqual(usage, [])
        run.assert_not_called()

    def test_only_uncertain_images_leave_in_order_in_isolated_batches(self, local, run):
        data = [PNG, jpeg(), webp(), jpeg(200), webp(200), jpeg(300)]
        local.side_effect = ["PRIVATE", ValueError(), " ", "local", ValueError(), ValueError()]
        requested = [[2, 3, 5], [6]]
        sent = []

        def inspect(args, **kw):
            ids = requested[len(sent)]
            paths = [Path(args[i + 1]) for i, arg in enumerate(args) if arg == "--image"]
            self.assertEqual([p.read_bytes() for p in paths], [data[i - 1] for i in ids])
            self.assertEqual(set(Path(kw["cwd"]).iterdir()), set(paths))
            self.assertIn(str(ids), kw["input"])
            self.assertNotIn("PRIVATE", kw["input"])
            self.assertEqual(args[args.index("--web-search") + 1], "disabled")
            self.assertIn("--ephemeral", args)
            self.assertEqual(args[args.index("--model") + 1], "model")
            sent.append(paths)
            return answer(
                [
                    {"page": i, "no_text": True} if i == 3 else {"page": i, "text": f"p{i}"}
                    for i in ids
                ]
            )

        run.side_effect = inspect
        rows, usage = vision.read(data, model="model")
        self.assertEqual([row["page"] for row in rows], list(range(1, 7)))
        self.assertEqual(
            [row.get("text") for row in rows], ["PRIVATE", "p2", None, "local", "p5", "p6"]
        )
        self.assertEqual(rows[2], {"page": 3, "no_text": True})
        self.assertEqual([row["pages"] for row in usage], requested)
        for row in usage:
            self.assertEqual(row["input_tokens"], 16)
            self.assertEqual(row["searches"], 0)
            self.assertTrue(row["prompt_version"])
        self.assertFalse(any(p.exists() for paths in sent for p in paths))

    def test_invalid_format_rejected_before_any_model_call(self, local, run):
        local.side_effect = ValueError("PRIVATE")
        for data in ([], [PNG, b"PRIVATE"], [webp(16000, 16000)], [None], [jpeg()[:-1]]):
            with self.assertRaises(ValueError) as error:
                vision.read(data)
            self.assertNotIn("PRIVATE", str(error.exception))
        with self.assertRaises(ValueError):
            backend.ask("question", images=[PNG], search=True)
        with self.assertRaises(ValueError):
            backend.ask("question", images=[b"PRIVATE"])
        run.assert_not_called()

    def test_omitted_unclear_ambiguous_or_disordered_pages_fail_closed(self, local, run):
        local.side_effect = ValueError("PRIVATE")
        first = {"page": 1, "text": "PRIVATE"}
        second = {"page": 2, "text": "example"}
        for pages in [
            [],
            [first],
            [second, first],
            [first, first],
            [first, second, second],
            [first, {"page": 2, "unreadable": True}],
            [first, {"page": 2, "text": ""}],
            [first, {"page": 2, "text": "文字[看不清]"}],
            [first, {"page": 2, "text": "[unreadable]"}],
            [first, {"page": 2, "text": "line\ufffd"}],
            [first, {"page": 2, "no_text": False}],
            [first, {"page": 2, "no_text": 1}],
            [first, dict(second, no_text=True)],
            [dict(first, page=True), second],
            None,
        ]:
            run.return_value = answer(pages)
            with self.assertRaises(ValueError) as error:
                vision.read([PNG, webp()])
            self.assertNotIn("PRIVATE", str(error.exception))
            self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

    def test_timeout_removes_all_images_without_printing_paths(self, local, run):
        local.side_effect = ValueError
        run.side_effect = subprocess.TimeoutExpired("PRIVATE", 1)
        with self.assertRaises(ValueError) as error:
            vision.read([PNG])
        self.assertNotIn("PRIVATE", str(error.exception))
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

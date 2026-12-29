import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from examples import demo
from siftmemo.journal import Journal
from siftmemo.recall import match


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd())))

    def test_offline_fixture_exercises_real_recall_rollback_and_frozen_inputs(self):
        with (
            patch("socket.socket", side_effect=AssertionError("offline")),
            redirect_stdout(io.StringIO()),
        ):
            demo.run(self.root)
        with Journal(self.root, readonly=True) as log:
            events = log.events()
            decisions = [log.replay(e["id"]) for e in events if e["kind"] == "decision"]
            first = decisions[0]["request"]["input"]
            self.assertEqual(first["context"]["history"], [])
            self.assertNotIn("submission", json.dumps(first))
            self.assertEqual(len(first["items"]), 4)
            (alternative,) = [i for i in first["items"] if i["alternative_to"]]
            original = next(i for i in first["items"] if i["key"] == alternative["alternative_to"])
            self.assertIn("oppose", [e["stance"] for e in original["check"]["evidence"]])
            self.assertTrue(
                any(
                    all(c["decision"] == "reject" for c in d["decision"]["choices"])
                    for d in decisions
                )
            )
            self.assertTrue(
                any(e["kind"] == "revoke" and e["data"]["key"] == original["key"] for e in events)
            )
            self.assertTrue(decisions[-1]["request"]["input"]["context"]["history"])
            (live,) = log.memories()
            self.assertEqual((live["key"], live["status"]), (alternative["key"], "active"))
            self.assertEqual(match("请核对稿件的摘要数字和正文表格", [live]), [live])
            self.assertEqual(match("请写一份图书馆的闭馆通知", [live]), [])
            self.assertEqual(match("仅翻译这篇论文的摘要和表格数字", [live]), [])

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-S", "-m", "examples.demo", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
            env={
                **os.environ,
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "PYTHONUTF8": "1",
            },
        )

    def test_command_leaves_no_workspace_and_reproduces_redacted_sample(self):
        result = self.invoke()
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn(str(self.root), result.stdout)
        for text in ("合成", "未调用模型", "trial", "active", "撤销", "$siftmemo", "draft.md"):
            self.assertIn(text, result.stdout)
        export = self.root / "sample.jsonl"
        self.invoke("--export", export.name)
        self.assertEqual(list(self.root.iterdir()), [export])
        fixture = Path(demo.__file__).with_name("replay.redacted.jsonl")
        self.assertEqual(export.read_bytes(), fixture.read_bytes())
        data = export.read_text(encoding="utf-8")
        for value in ("example.org", "摘要", "expected", "submission", str(self.root)):
            self.assertNotIn(value, data)
        rows = [json.loads(line) for line in data.splitlines()]
        self.assertEqual(
            [e["data"]["signal"] for e in rows if e["kind"] == "outcome"], ["model", "reference"]
        )

    def test_existing_export_is_not_overwritten(self):
        export = self.root / "existing.jsonl"
        export.write_bytes(b"unrelated")
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke("--export", export.name)
        self.assertEqual(export.read_bytes(), b"unrelated")

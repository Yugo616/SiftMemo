import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_selection import item, pick, review


class CLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tool = [sys.executable, "-m", "siftmemo", "--workspace", str(self.root)]

    def cli(self, *args, payload=None, fails=False):
        raw = json.dumps(payload) if payload is not None else ""
        result = subprocess.run(
            self.tool + list(args),
            input=raw,
            capture_output=True,
            text=True,
            cwd=self.root if self.tool[1] != "-m" else None,
        )
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout if "export" in args else json.loads(result.stdout)

    def test_portable_install_and_new_process_recall(self):
        self.cli("init", "--auto-recall", "--mode", "task")
        self.tool = [sys.executable, ".agents/skills/siftmemo/scripts/siftmemo.pyz"]
        self.assertTrue((self.root / "AGENTS.md").exists())
        s = self.cli("feed", "--text", "Use a short label. PRIVATE")["source"]
        x = self.cli("extract", s, "--response", "-", payload={"items": [item()]})["extract"]
        b = self.cli(
            "verify",
            x,
            "--response",
            "-",
            payload={"queries": [], "alternatives": [], "checks": [review()]},
        )["verify"]
        result = self.cli("select", b, "--context", "-", payload={"task": "draft PRIVATE"})
        self.assertIn("PRIVATE", result["prompt"])
        self.cli("decide", result["request"], fails=True)
        d = self.cli(
            "decide",
            result["request"],
            "--response",
            "-",
            payload={"choices": [pick()], "usage": {"input_tokens": 74, "model": "PRIVATE"}},
        )["decision"]
        self.assertEqual(self.cli("recall", "--task", "overlap in legend"), [])
        snap = self.cli("replay", d)
        self.assertEqual(snap["decision"]["usage"]["input_tokens"], 74)
        self.cli("apply", d)
        mem = self.cli("recall", "--task", "legend overlap")[0]
        self.assertEqual(self.cli("recall", "--task", "API documentation"), [])
        self.cli("outcome", mem["id"], "--result", "win", "--note", "PRIVATE")
        self.assertEqual(self.cli("recall", "--task", "legend overlap")[0]["status"], "trial")
        self.cli("revoke", mem["id"], "--note", "PRIVATE")
        self.assertEqual(self.cli("recall", "--task", "legend overlap"), [])
        self.assertEqual(self.cli("replay", d), snap)
        lines = self.cli("export")
        self.assertNotIn("PRIVATE", lines)
        self.assertEqual(len([json.loads(line) for line in lines.splitlines()]), 8)

    def test_config_exposes_only_mode_and_budget(self):
        self.cli("init", "--mode", "workspace", "--facts", "-", payload=["PRIVATE"])
        self.assertEqual(self.cli("config"), {"mode": "workspace", "budget": 1})

    def test_read_errors_do_not_create_records(self):
        self.cli("init")
        self.cli("feed", "--url", "file:///etc/hosts", fails=True)
        self.cli("feed", "--text", "", fails=True)
        self.assertFalse(self.cli("log"))
        self.cli("replay", "nope", fails=True)
        self.assertFalse(self.cli("log"))

    def test_accepts_input_via_stdin_and_can_stop_without_approval(self):
        self.cli("init")
        s = self.cli("feed", "--file", "-", payload="source")["source"]
        x = self.cli("extract", s, "--response", "-", payload={"items": []})["extract"]
        b = self.cli("verify", x)["verify"]
        d = self.cli("select", b, "--apply")["decision"]
        self.assertEqual(self.cli("replay", d)["decision"]["choices"], [])
        self.assertEqual(self.cli("recall", "--task", "anything"), [])

    def test_invalid_options_cannot_send_a_source(self):
        from unittest.mock import patch

        from siftmemo.cli import _answer
        from siftmemo.journal import Journal

        with self.assertRaises((ValueError, OSError)):
            _answer("")
        self.cli("init")
        with patch("siftmemo.workflow.ask", side_effect=AssertionError("called backend")):
            from siftmemo.cli import _choose, parser

            with Journal(self.root) as log:
                args = parser().parse_args(["learn", "--budget", "-1", "--text", "private"])
                with self.assertRaises(ValueError):
                    _choose(log, args)
                self.assertFalse(log.events())

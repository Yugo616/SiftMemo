import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from siftmemo.backend import ask


def reply(*events):
    return subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, events)), "")


def message(text, phase="final_answer"):
    return {
        "type": "item.completed",
        "item": {
            "type": "agent_message",
            "phase": phase,
            "text": text,
        },
    }


DONE = {"type": "turn.completed"}


@patch.dict(os.environ, {"SIFTMEMO_TIMEOUT": "40", "PRIVATE_TEST_KEY": "secret"})
@patch("siftmemo.backend.subprocess.run")
class BackendTests(unittest.TestCase):
    def test_stdin_in_fresh_directory_with_tools_disabled(self, run):
        prompt = "只读 --search $(do_not_execute)"

        def inspect(args, **kw):
            self.assertEqual(args[:2], ["codex", "exec"])
            self.assertEqual(args[-1], "-")
            self.assertNotIn(prompt, args)
            self.assertEqual(kw["input"], prompt)
            self.assertFalse(kw.get("shell"))
            self.assertNotIn("PRIVATE_TEST_KEY", kw["env"])
            self.assertEqual(kw["timeout"], 40)
            self.assertEqual(list(Path(kw["cwd"]).iterdir()), [])
            self.assertEqual(args[args.index("--web-search") + 1], "disabled")
            self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
            for option in (
                "--ephemeral",
                "--skip-git-repo-check",
                "--json",
                "--ignore-user-config",
                "--no-read-memories",
                "--no-subagents",
                "mcp_servers={}",
                "project_doc_max_bytes=0",
            ):
                self.assertIn(option, args)
            for flag in ("apps", "hooks", "plugins", "shell_tool", "unified_exec", "memories"):
                self.assertIn(("--disable", flag), list(zip(args, args[1:], strict=False)))
            return reply(message('{"ok":true}'), DONE)

        run.side_effect = inspect
        data, meta = ask(prompt)
        self.assertEqual(data, {"ok": True})
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
        self.assertIsInstance(meta["seconds"], float)
        self.assertEqual(
            meta,
            dict(
                model="unknown",
                input_tokens=None,
                output_tokens=None,
                cached_tokens=None,
                cost_usd=None,
                seconds=meta["seconds"],
                searches=0,
            ),
        )

    def test_real_event_shape_and_search_accounting(self, run):
        tool = {"id": "w1", "type": "web_search", "query": "test"}
        wrapper = {"id": "e1", "type": "tool_call", "tool": "exec"}
        run.return_value = reply(
            {"type": "thread.started", "thread_id": "ignore"},
            {"type": "item.completed", "item": {"type": "error", "severity": "warning"}},
            {"type": "turn.started"},
            message("checking...", "commentary"),
            {"type": "item.started", "item": wrapper},
            {"type": "item.started", "item": tool},
            {"type": "item.completed", "item": tool},
            {"type": "item.completed", "item": wrapper},
            message('{"source":"已查"}'),
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 42,
                    "cached_input_tokens": 0,
                    "output_tokens": 16,
                    "reasoning_output_tokens": 3,
                },
            },
        )
        data, meta = ask("test", model="test-model", search=True)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--web-search") + 1], "live")
        self.assertEqual(args[args.index("--model") + 1], "test-model")
        self.assertEqual(data, {"source": "已查"})
        self.assertEqual(
            meta,
            dict(
                model="test-model",
                input_tokens=42,
                cached_tokens=0,
                output_tokens=16,
                cost_usd=None,
                seconds=meta["seconds"],
                searches=1,
            ),
        )

    def test_fail_closed_on_incomplete_malformed_or_unsafe_events(self, run):
        for result in (
            reply(message("[]"), DONE),
            reply(message('{"x":NaN}'), DONE),
            reply(message("secret"), DONE),
            reply(message("{}")),
            reply(message("{}", "commentary"), DONE),
            reply(message("{}"), {"type": "turn.failed", "message": "secret"}),
            reply({"type": "item.started", "item": {"type": "mcp_tool_call"}}, message("{}"), DONE),
            reply({"type": "item.completed", "item": {"type": "web_search"}}, message("{}"), DONE),
            subprocess.CompletedProcess([], 1, "secret", "secret"),
        ):
            with self.subTest(result=result):
                run.return_value = result
                with self.assertRaises(ValueError) as exc:
                    ask("secret")
                self.assertNotIn("secret", str(exc.exception))

    def test_timeout_and_missing_cli_are_sanitized(self, run):
        for failure in (subprocess.TimeoutExpired("secret", 10), FileNotFoundError("secret")):
            run.side_effect = failure
            with self.assertRaises(ValueError) as exc:
                ask("secret")
            self.assertNotIn("secret", str(exc.exception))

    def test_invalid_timeout_is_rejected_before_running(self, run):
        for value in ("", "zero", "0", "-1", "NaN", "inf"):
            with patch.dict(os.environ, {"SIFTMEMO_TIMEOUT": value}):
                with self.assertRaises(ValueError):
                    ask("test")
        run.assert_not_called()

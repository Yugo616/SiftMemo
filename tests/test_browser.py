import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from siftmemo import browser

X = "https://x.com/writer/status/123"
NOTE = "https://www.xiaohongshu.com/explore/a"


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.active = "t2"
        self.url = X
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "SIFTMEMO_BROWSER_SESSION": "designated",
                    "AGENT_BROWSER_PROFILE": "PRIVATE",
                    "AGENT_BROWSER_AUTO_CONNECT": "true",
                },
            )
        )
        self.enterContext(patch("siftmemo.browser.subprocess.run", side_effect=self.run_cli))

    def run_cli(self, cmd, **kwargs):
        self.assertNotIn("AGENT_BROWSER_PROFILE", kwargs["env"])
        self.assertNotIn("AGENT_BROWSER_AUTO_CONNECT", kwargs["env"])
        self.assertNotIn("shell", kwargs)
        args = cmd[cmd.index("--json") + 1 :]
        self.commands.append(args)
        data = {}
        if args[0] == "batch":
            self.assertEqual(json.loads(kwargs["input"]), [["open", X]])
            return SimpleNamespace(
                returncode=0, stdout=json.dumps([{"success": True, "result": {}}])
            )
        if args[:2] == ["session", "list"]:
            data = {"sessions": ["designated"]}
        if args[:2] == ["tab", "new"]:
            data = {"tabId": "t2"}
        if args[:2] == ["tab", "list"]:
            data = {"tabs": [{"tabId": self.active, "active": True, "url": self.url}]}
        if args[0] == "eval":
            data = {"result": self.url}
        if args[0] == "get":
            data = {"url": self.url}
        if args[0] == "screenshot":
            Path(args[-1]).write_bytes(b"png")
        return SimpleNamespace(returncode=0, stdout=json.dumps({"success": True, "data": data}))

    def test_missing_browser_or_private_tab_does_not_leak_details(self):
        with patch("siftmemo.browser.subprocess.run", side_effect=OSError("PRIVATE")):
            with self.assertRaisesRegex(ValueError, "浏览器") as error:
                browser.capture(X)
            self.assertNotIn("PRIVATE", str(error.exception))
        self.active = "t9"
        with self.assertRaises(ValueError):
            browser.capture(X)
        self.assertNotIn("eval", [c[0] for c in self.commands])
        self.assertIn(["tab", "close", "t2"], self.commands)
        self.assertNotIn(["close"], self.commands)

    def test_confines_navigation_and_closes_only_its_own_tab(self):
        with self.assertRaises(ValueError):
            browser.capture("https://example.org/")
        self.assertFalse(self.commands)
        with browser.Tab("x") as tab:
            self.assertEqual(tab.open(X), X)
            self.assertEqual(tab.png("article img"), b"png")
            with self.assertRaises(ValueError):
                tab.open(NOTE)
            self.url = "https://x.com/i/flow/login?token=PRIVATE"
            with self.assertRaises(ValueError) as e:
                tab.open(X)
            self.assertNotIn("PRIVATE", str(e.exception))
            self.assertFalse(any(NOTE in arg for c in self.commands for arg in c))
        self.assertIn(["tab", "close", "t2"], self.commands)
        self.assertNotIn(["close"], self.commands)

    def test_named_session_must_be_active(self):
        with patch.dict(os.environ, {"SIFTMEMO_BROWSER_SESSION": "not-open"}):
            with self.assertRaisesRegex(ValueError, "会话"):
                browser.capture(X)
        self.assertEqual(self.commands, [["session", "list"]])

    def test_different_platform_same_number_cannot_be_read(self):
        with browser.Tab("x") as tab:
            tab.open(X)
            self.url = "https://www.xiaohongshu.com/explore/123"
            with self.assertRaises(ValueError):
                tab.eval("document.title")
            self.assertNotIn("eval", [c[0] for c in self.commands])

    def test_temporary_session_has_no_ambient_profile_and_is_closed(self):
        with patch.dict(os.environ, {"SIFTMEMO_BROWSER_SESSION": "", "AGENT_BROWSER_SESSION": ""}):
            with browser.Tab("x") as tab:
                tab.open(X)
            self.assertIn(["close"], self.commands)

    def test_upgrades_before_opening_and_rejects_http_redirect(self):
        with browser.Tab("x") as tab:
            insecure = X.replace("https:", "http:")
            self.assertEqual(tab.open(insecure), X)
            self.url = insecure
            with self.assertRaises(ValueError):
                tab.eval("document.title")

    def test_vision_never_receives_screenshots_from_a_designated_session(self):
        from test_ocr import PNG

        from siftmemo.vision import screenshot

        with (
            patch("siftmemo.ocr.transcribe", side_effect=ValueError),
            patch(
                "siftmemo.backend.ask",
                return_value=({"pages": [{"page": 1, "text": "diagram label"}]}, {}),
            ) as ask,
        ):
            tab = browser.Tab("x", allow_vision=True)
            with self.assertRaises(ValueError):
                screenshot(tab, PNG, 2, X)
            ask.assert_not_called()
            with patch.dict(os.environ, {"SIFTMEMO_BROWSER_SESSION": ""}):
                tab = browser.Tab("x", allow_vision=True)
                self.assertEqual(screenshot(tab, PNG, 2, X), {"page": 2, "text": "diagram label"})
                self.assertEqual(tab.vision_usage[0]["pages"], [2])
                self.assertEqual(tab.vision_usage[0]["post_id"], "123")
                ask.assert_called_once()
                with self.assertRaises(ValueError):
                    screenshot(browser.Tab("x"), PNG, 2, X)
                ask.assert_called_once()

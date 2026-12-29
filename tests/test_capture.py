import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from siftmemo import capture, cli
from siftmemo.journal import Journal, initialize
from siftmemo.redact import redact
from siftmemo.workflow import analysis_prompt

NOTE = "https://www.xiaohongshu.com/explore/abc"
SHARE = "http://xhslink.com/o/demo?from=PRIVATE"
X = "https://x.com/author/status/1"
SECOND = "https://x.com/author/status/2"


def piece(url, body="Recompute each rate using the same units.", **fields):
    return dict(url=url, body=body, images=[], image_count=0, complete=True) | fields


def article(url=NOTE, *posts):
    return dict(resolved_url=url, posts=list(posts) or [piece(url)], thread_complete=True)


class CaptureTests(unittest.TestCase):
    def test_check_media_link_against_post_and_recognize_login_overlay(self):
        for link in [X + "/photo/3", X + "/video/1"]:
            with self.assertRaises(ValueError):
                capture.validate(link, article(X), "codex")
        for image in ("登录后查看全文", "当前笔记暂时无法浏览", "图文… 展开全文"):
            with self.assertRaises(ValueError):
                capture.validate(
                    NOTE,
                    article(NOTE, piece(NOTE, image_count=1, images=[{"page": 1, "text": image}])),
                    "browser",
                )
        p = piece(
            NOTE,
            "",
            image_count=1,
            images=[{"page": 1, "text": "Check central values against tables."}],
        )
        with self.assertRaises(ValueError):
            capture.validate(NOTE, article(NOTE, p), "codex")
        p["image_body"] = True
        self.assertIn("central", capture.validate(NOTE, article(NOTE, p), "codex")["text"])
        with self.assertRaises(ValueError):
            capture.validate(NOTE, article(NOTE, p | {"body": "详见图三和图四"}), "codex")

    def test_shared_session_does_not_enable_public_search_implicitly(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch("siftmemo.capture.static_capture", side_effect=ValueError),
            patch("siftmemo.browser.capture", return_value=article() | {"shared": True}),
        ):
            initialize(root)
            with Journal(root) as log:
                for extra, visibility in [([], "private"), (["--public"], "public")]:
                    a = cli.parser().parse_args(["feed", "--url", SHARE, *extra])
                    src = cli.dispatch(log, a)["source"]
                    self.assertEqual(log.get(src)["data"]["visibility"], visibility)

    def test_selects_static_first_and_only_falls_back_when_needed(self):
        with (
            patch("siftmemo.capture.static_capture") as static,
            patch("siftmemo.browser.capture") as browser,
        ):
            static.return_value = article()
            first = capture.read("笔记标题 " + SHARE + " 复制后打开小红书")
            self.assertEqual(first["origin"], SHARE)
            self.assertNotIn("笔记标题", first["text"])
            self.assertEqual(first["capture"]["via"], "static")
            browser.assert_not_called()
            static.return_value["thread_complete"] = False
            browser.return_value = article()
            self.assertEqual(capture.read(SHARE)["capture"]["via"], "browser")
            browser.assert_called_once_with(SHARE)
            static.side_effect = ValueError("no body")
            with self.assertRaises(capture.Incomplete):
                capture.read(SHARE, browser="codex")
            browser.assert_called_once()

    def test_no_authorized_browser_for_arbitrary_websites(self):
        with (
            patch("siftmemo.reader.read_url", side_effect=ValueError),
            patch("siftmemo.browser.capture") as browser,
        ):
            with self.assertRaises(ValueError):
                capture.read("https://x.com.other.test/author/status/1")
            browser.assert_not_called()

    def test_images_in_order_and_non_text_is_explicit(self):
        data = article()
        data["posts"][0].update(
            image_count=2,
            images=[
                {"page": 1, "text": "Look at the denominator"},
                {"page": 2, "no_text": True},
            ],
        )
        result = capture.validate(SHARE, data, "codex")
        self.assertIn("denominator", result["text"])
        self.assertEqual(result["capture"]["posts"][0]["image_count"], 2)
        self.assertNotIn("PRIVATE", result["text"])
        for images in [
            [],
            [{"page": 1, "text": "read"}],
            [{"page": 1, "text": "a"}, {"page": 1, "text": "b"}],
            [{"page": 1, "text": "a"}, {"page": 2, "text": ""}],
            [{"page": True, "text": "a"}, {"page": 2, "no_text": 1}],
        ]:
            data["posts"][0]["images"] = images
            with self.assertRaises(ValueError):
                capture.validate(SHARE, data, "codex")

    def test_no_truncated_or_ungrounded_captures(self):
        for broken in [
            article("https://x.com/example/status/3"),
            article("https://www.xiaohongshu.com/404"),
            article(NOTE, piece("https://xiaohongshu.com/explore/other")),
            article(NOTE, piece(NOTE, "Only title", title="Only title")),
            article(NOTE, piece(NOTE, "仅标题", complete=False)),
            article(NOTE, piece(NOTE, "", title="only title")),
            article(NOTE, piece(NOTE, "Check these three items…")),
            article(NOTE, piece(NOTE, "下面是… 展开全文")),
            article(NOTE, piece(NOTE, "当前笔记暂时无法浏览")),
            article(NOTE, piece(NOTE, "登录后查看全文")),
            article(NOTE, piece(NOTE, "Sign in to continue")),
            article(NOTE, piece(NOTE, "见图 3 中的示例")),
            article(NOTE, piece(NOTE, "示例", image_count=True)),
            article() | dict(thread_complete=False),
            article() | dict(posts=[]),
            article() | dict(post_count=2),
        ]:
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                capture.validate(NOTE, broken, "codex")

    def test_related_thread_contains_target_only_once_and_preserves_order(self):
        a = piece(X, "1/2 First.")
        b = piece(SECOND, "2/2 Second.", reply_to="1")
        result = capture.validate(SECOND, article(SECOND, a, b), "codex")
        self.assertLess(result["text"].index("First"), result["text"].index("Second"))
        for posts in [
            [a],
            [b],
            [a, b | {"reply_to": "42"}],
            [a, b | {"url": SECOND.replace("author", "other")}],
            [a, b | {"body": "3/3 Third"}],
            [a, a],
            [piece(X, "🧵 Some advice")],
            [piece(X, "Here is a thread:")],
            [piece(X, "1/ First.")],
        ]:
            with self.subTest(posts=posts), self.assertRaises(ValueError):
                capture.validate(X, article(X, *posts), "codex")

    def test_codex_handoff_stores_once_sanitizes_and_uses_real_pipeline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            initialize(root)
            args = ["--workspace", folder]

            def call(*cmd, payload):
                out, err = io.StringIO(), io.StringIO()
                with (
                    patch("sys.stdin", io.StringIO(payload)),
                    redirect_stdout(out),
                    redirect_stderr(err),
                ):
                    status = cli.main([*args, *cmd])
                return status, out.getvalue(), err.getvalue()

            with (
                patch("siftmemo.capture.static_capture", side_effect=ValueError("PRIVATE")),
                patch("siftmemo.workflow.ask", return_value=({"items": []}, {})) as model,
            ):
                status, _, error = call("learn", "--browser", "codex", "--url", "-", payload=SHARE)
                self.assertEqual(status, 3)
                self.assertNotIn("PRIVATE", error)
                self.assertIn("browser_required", error)
                with Journal(root, readonly=True) as log:
                    self.assertFalse(log.events())
                payload = article() | {"origin": SHARE, "post_count": 1}
                status, _, error = call(
                    "learn",
                    "--capture",
                    "-",
                    payload=json.dumps(payload | {"thread_complete": False}),
                )
                self.assertNotEqual(status, 0)
                model.assert_not_called()
                status, out, err = call("learn", "--capture", "-", payload=json.dumps(payload))
                self.assertEqual(status, 0, err)
                result = json.loads(out)
                self.assertEqual(result["choices"], [])
                self.assertEqual(result["capture"], {"via": "codex", "posts": 1, "images": 0})
                self.assertNotIn("PRIVATE", out)
                with Journal(root, readonly=True) as log:
                    event = log.get(result["source"])
                    self.assertEqual(event["data"]["origin"], SHARE)
                    self.assertNotIn("PRIVATE", analysis_prompt(log, event)[0])
                    self.assertNotIn("PRIVATE", json.dumps(redact(log.events())))
                    self.assertEqual(len([e for e in log.events() if e["kind"] == "source"]), 1)

    def test_signals_are_secondary_and_excluded_from_extraction_and_exports(self):
        payload = article() | dict(
            comments=[{"role": "reader", "text": "更正，分母应为 40。"}],
            author={"labels": ["平台标注自动化"], "samples": ["PRIVATE A", "PRIVATE B"]},
        )
        p = capture.validate(NOTE, payload, "codex")
        signals = p["capture"]["signals"]
        self.assertEqual(signals["comments"][0]["role"], "reader")
        self.assertTrue(signals["author"]["platform_automation_label"])
        self.assertNotIn("PRIVATE", json.dumps(p))
        with tempfile.TemporaryDirectory() as folder:
            initialize(folder)
            with Journal(folder) as log:
                uid = log.source(**p, visibility="public")
                self.assertNotIn("更正", analysis_prompt(log, log.get(uid))[0])
                ext = log.extract(uid, {"items": []})
                prompt = analysis_prompt(log, log.get(ext))[0]
                self.assertIn("更正", prompt)
                self.assertIn("platform_automation_label", prompt)
                self.assertNotIn("更正", json.dumps(redact(log.events()), ensure_ascii=False))

    def test_incomplete_reads_are_separate_from_sources_and_export(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("siftmemo.capture.static_capture", side_effect=ValueError("partial")),
        ):
            initialize(folder)
            with Journal(folder) as log:
                with self.assertRaises(capture.Incomplete):
                    cli.dispatch(
                        log,
                        cli.parser().parse_args(["learn", "--url", SHARE, "--browser", "codex"]),
                    )
                self.assertEqual(log.events(), [])
                rows = cli.dispatch(log, cli.parser().parse_args(["gaps"]))
                self.assertEqual(rows[0]["origin"], SHARE)
                self.assertEqual(rows[0]["reason"], "browser_required")
                with patch(
                    "sys.stdin",
                    io.StringIO(
                        json.dumps(dict(origin=SHARE, reason="images", images=1, expected_images=2))
                    ),
                ):
                    cli.dispatch(log, cli.parser().parse_args(["gap", "-"]))
                self.assertEqual(
                    cli.dispatch(log, cli.parser().parse_args(["gaps"]))[1]["images"], 1
                )
                self.assertFalse(log.events())

    def test_missing_or_required_comment_blocks_learning(self):
        for record in [
            article() | {"missing": ["page"]},
            article(NOTE, piece(NOTE, "完整步骤在置顶评论")),
            article(NOTE, piece(NOTE, "方法见评论区")),
        ]:
            with self.assertRaises(ValueError):
                capture.validate(SHARE, record, "codex")
        r = article(NOTE, piece(NOTE, "方法见评论区")) | dict(
            comments=[{"text": "补充，先检查分母是否相同。", "role": "author"}]
        )
        self.assertIn("分母", capture.validate(SHARE, r, "codex")["text"])

    def test_mobile_gallery_only_calls_optional_vision_in_learn(self):
        urls = ["https://sns-web-i10.rednotecdn.com/1", "https://sns-web-i10.rednotecdn.com/2"]
        with (
            patch("siftmemo.reader.read_public", return_value=(NOTE, "og:image")),
            patch(
                "siftmemo.mobile.parse",
                return_value={
                    "title": "headline",
                    "body": "two pages",
                    "urls": urls,
                    "comments": [],
                },
            ),
            patch("siftmemo.reader.read_image", side_effect=lambda v: v.encode()),
            patch(
                "siftmemo.vision.read",
                return_value=(
                    [{"page": 1, "text": "First"}, {"page": 2, "text": "Second"}],
                    [{"pages": [2]}],
                ),
            ) as vision,
            patch("siftmemo.ocr.transcribe_image", side_effect=ValueError),
        ):
            with self.assertRaises(capture.Incomplete):
                capture.read(SHARE, browser="codex")
            vision.assert_not_called()
            data = capture.read(SHARE, browser="codex", allow_vision=True)
            self.assertEqual(vision.call_args.args[0], [u.encode() for u in urls])
            self.assertIn("Second", data["text"])
            self.assertEqual(data["capture"]["vision_usage"][0]["pages"], [2])

    def test_access_error_and_progress_preserved_without_sensitive_query(self):
        from siftmemo.share import PartialRead

        with (
            tempfile.TemporaryDirectory() as root,
            patch(
                "siftmemo.capture.static_capture",
                side_effect=PartialRead(
                    "images", resolved_url=NOTE + "?xsec_token=PRIVATE", images=1, expected_images=4
                ),
            ),
            patch("siftmemo.browser.capture", side_effect=ValueError("X 要求登录或验证。")),
            redirect_stderr(io.StringIO()) as err,
        ):
            initialize(root)
            self.assertEqual(cli.main(["--workspace", root, "feed", "--url", SHARE]), 3)
            result = json.loads(err.getvalue())
            self.assertNotIn("PRIVATE", err.getvalue())
            self.assertEqual(
                result["coverage"], {"reason": "login", "images": 1, "expected_images": 4}
            )
            with Journal(root, readonly=True) as log:
                self.assertEqual(
                    cli.dispatch(log, cli.parser().parse_args(["gaps"]))[0]["reason"], "login"
                )

    def test_no_lost_redirect_on_browser_handoff(self):
        with (
            patch("siftmemo.reader.redirect_x", return_value=X + "?token=PRIVATE"),
            patch("siftmemo.capture.static_capture", side_effect=ValueError),
        ):
            with self.assertRaises(capture.Incomplete) as error:
                capture.read("https://t.co/short", browser="codex")
            self.assertEqual(error.exception.scope["resolved_url"], X + "?token=PRIVATE")

    def test_required_author_steps_are_not_shortened_to_a_correction(self):
        note = article(NOTE, piece(NOTE, "评论区有完整步骤。"))
        for comments in (
            [],
            [{"role": "author", "text": "补充：详情见 https://example.org/PRIVATE。"}],
            [{"role": "author", "text": "补充：先复算。未完待续"}],
        ):
            with self.assertRaises(ValueError):
                capture.validate(NOTE, note | dict(comments=comments), "codex")
        note["comments"] = [
            {"role": "author", "text": "补充：先复算。再用样本均值。最后分组计算。"}
        ]
        self.assertIn("最后分组计算", capture.validate(NOTE, note, "codex")["text"])

    def test_deletions_and_registration_overlays(self):
        for body in (
            "请先登录小红书",
            "登录后体验更多内容",
            "笔记已被删除",
            "笔记暂时无法浏览",
            "Log in to see posts",
            "This Post was deleted by the Post author.",
            "This account’s posts are protected.",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                capture.validate(NOTE, article(NOTE, piece(NOTE, body)), "codex")

    def test_fails_closed_with_measured_progress_on_browser_and_vision_error(self):
        from test_gallery import Tab, frame
        from test_ocr import PNG

        from siftmemo import browser

        with (
            patch("siftmemo.capture.static_capture", side_effect=ValueError),
            patch.object(browser, "Tab") as adapter,
            patch("siftmemo.ocr.transcribe", side_effect=["first", ValueError()]),
        ):
            t = Tab(frame(1, key="abc"), frame(2, key="abc"))
            t.open = lambda url: NOTE
            t.shared = True
            t.vision_usage = []
            adapter.return_value.__enter__.return_value = t
            with self.assertRaises(capture.Incomplete) as err:
                capture.read(SHARE)
            self.assertEqual(err.exception.scope["expected_images"], 2)
            self.assertEqual(err.exception.scope["images"], 1)
            self.assertEqual(err.exception.scope["resolved_url"], NOTE)
        with (
            patch("siftmemo.reader.read_public", return_value=(NOTE, "og:image")),
            patch(
                "siftmemo.mobile.parse",
                return_value={
                    "title": "headline",
                    "body": "full",
                    "urls": ["a", "b"],
                    "comments": [],
                },
            ),
            patch("siftmemo.reader.read_image", return_value=PNG),
            patch("siftmemo.ocr.transcribe_image", side_effect=["good", ValueError()]),
            patch("siftmemo.backend.ask", side_effect=ValueError()),
        ):
            with self.assertRaises(capture.Incomplete) as err:
                capture.read(SHARE, browser="codex", allow_vision=True)
            self.assertEqual(err.exception.scope["images"], 1)
            self.assertEqual(err.exception.scope["expected_images"], 2)

    def test_progress_lines_inside_complete_images_are_not_expansion_controls(self):
        for progress in ("Preparing report...", "计算中…"):
            full = progress + "\nResult: passed\nRows checked: 42"
            p = piece(X, images=[{"page": 1, "text": full}], image_count=1)
            self.assertIn(full, capture.validate(X, article(X, p), "codex")["text"])
        for cut in (
            "第一段\n显示更多\n下一段",
            "语句被截断…",
            "Incomplete...",
            "话题… 展开全文\n#技巧",
        ):
            p = piece(X, images=[{"page": 1, "text": cut}], image_count=1)
            with self.assertRaises(ValueError):
                capture.validate(X, article(X, p), "codex")
        with self.assertRaises(ValueError):
            capture.validate(X, article(X, piece(X, "Unexpanded…\n#example")), "codex")

import unittest
from unittest.mock import patch

from siftmemo import gallery

URL = "https://www.xiaohongshu.com/explore/synthetic?share=PRIVATE"


def frame(page=1, count=2, **changes):
    return {
        "key": "synthetic",
        "body": "核对摘要数字与正文表格。",
        "title": "教程",
        "gate": False,
        "clipped": False,
        "video": False,
        "gallery": count > 0,
        "indexes": [str(i) for i in range(count)],
        "active": str(page - 1) if count else None,
        "counter": f"{page}/{count}" if count else "",
        "ready": True,
        "next": page < count,
        **changes,
    }


class Tab:
    def __init__(self, *states):
        self.states = states
        self.page = 0
        self.captures = []
        self.waits = []

    def wait(self, js):
        self.waits.append(js)
        if self.page >= len(self.states):
            raise ValueError(URL)

    def eval(self, js):
        if "PRIVATE" in js:
            raise AssertionError("URL in browser expression")
        return self.states[self.page]

    def click(self, target):
        if target != "#noteContainer .arrow-controller.right":
            raise AssertionError(target)
        self.page += 1

    def png(self, target):
        if not target.startswith("#noteContainer "):
            raise AssertionError(target)
        self.captures.append(target)
        return f"image {self.page + 1}".encode()


class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.ocr = self.enterContext(patch("siftmemo.ocr.transcribe", side_effect=bytes.decode))

    def test_keeps_page_order_ignores_title_and_does_not_loop(self):
        tab = Tab(frame(1), frame(2))
        result = gallery.capture(tab, URL)
        self.assertEqual(result["resolved_url"], URL)
        self.assertTrue(result["thread_complete"])
        self.assertEqual(
            result["posts"],
            [
                {
                    "url": URL,
                    "body": frame()["body"],
                    "complete": True,
                    "image_count": 2,
                    "images": [{"page": 1, "text": "image 1"}, {"page": 2, "text": "image 2"}],
                }
            ],
        )
        self.assertEqual(tab.page, 1)
        self.assertEqual(len(tab.captures), 2)
        self.assertIn(".swiper-slide-active", tab.captures[0])
        self.assertGreaterEqual(len(tab.waits), 2)

    def test_not_yet_rendered_gallery_and_simple_single_picture(self):
        text = Tab(frame(count=0))
        with self.assertRaises(ValueError):
            gallery.capture(text, URL)
        self.assertFalse(text.captures)
        one = Tab(frame(count=1, indexes=[], active=None, counter=""))
        self.assertEqual(gallery.capture(one, URL)["posts"][0]["image_count"], 1)
        self.assertIn(".note-slider-img", one.captures[0])

    def test_missing_or_clipped_note_never_succeeds(self):
        for change in [
            {"body": ""},
            {"body": "教程"},
            {"body": "短文…"},
            {"body": "短文... 展开"},
            {"body": "短文... 展开全文\n#投稿"},
            {"body": "详情见图，左滑查看"},
            {"body": "登录后查看全文"},
            {"body": "打开App阅读全文"},
            {"clipped": True},
            {"video": True},
            {"gate": True},
            {"key": "different"},
        ]:
            with self.subTest(change), self.assertRaises(ValueError):
                gallery.capture(Tab(frame(count=0, **change)), URL)
        with self.assertRaises(ValueError):
            gallery.capture(Tab(frame(count=1, body="")), URL)
        self.ocr.assert_not_called()

    def test_several_readable_pages_can_be_the_content(self):
        result = gallery.capture(Tab(frame(body=""), frame(2, body="")), URL)
        self.assertEqual(result["posts"][0]["body"], "")
        self.assertEqual(len(result["posts"][0]["images"]), 2)

    def test_bad_pagination_never_returns_a_prefix(self):
        for states in [
            [frame(indexes=["0", "2"])],
            [frame(indexes=["0", "0"])],
            [frame(counter="1/3")],
            [frame(counter="")],
            [frame(count=1, counter="", next=True)],
            [frame(2)],
            [frame(ready=False)],
            [frame(next=False)],
            [frame()],
            [frame(), frame()],
            [frame(), frame(2, 3)],
            [frame(), frame(2, body="另一篇。")],
            [frame(), frame(2, gate=True)],
            [frame(), frame(2, active="0")],
            [frame(), frame(2, ready=False)],
        ]:
            with self.subTest(states):
                with self.assertRaises(ValueError) as error:
                    gallery.capture(Tab(*states), URL)
                self.assertNotIn("PRIVATE", str(error.exception))

    def test_identifies_failed_page_and_sanitizes_errors(self):
        for error in [ValueError(URL), ""]:
            self.ocr.side_effect = ["page one", error]
            with self.assertRaisesRegex(ValueError, "第 2 页") as failure:
                gallery.capture(Tab(frame(), frame(2)), URL)
            self.assertNotIn("PRIVATE", str(failure.exception))

    def test_automatic_page_advance_during_screenshot_invalidates_read(self):
        tab = Tab(frame(), frame(2))

        def changed(_):
            tab.page = 1
            return b"image two"

        tab.png = changed
        with self.assertRaisesRegex(ValueError, "第 1 页"):
            gallery.capture(tab, URL)

    def test_stale_image_with_new_page_number_is_not_accepted(self):
        tab = Tab(frame(), frame(2))
        tab.png = lambda _: b"old image"
        with self.assertRaisesRegex(ValueError, "第 2 页"):
            gallery.capture(tab, URL)

    def test_rendered_note_includes_only_requested_clues(self):
        clues = {
            "comments": [{"role": "author", "text": "更正，先校对单位。"}],
            "author": {"labels": ["含 AI 生成内容"]},
        }
        tab = Tab(frame(count=1))
        tab.eval = lambda js: (
            (clues | {"extra": "discard"}) if ".comment-item" in js else tab.states[0]
        )
        result = gallery.capture(tab, URL)
        for k, v in clues.items():
            self.assertEqual(result[k], v)
        self.assertNotIn("extra", result)

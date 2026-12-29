import unittest
from unittest.mock import patch

from siftmemo import thread


def link(index, author="writer"):
    return f"https://x.com/{author}/status/{index}"


def page(index, body, *, prev=None, following=None, **attrs):
    return {
        "url": link(index),
        "body": body,
        "prev": link(prev) if prev else None,
        "following": link(following) if following else None,
        "photos": [],
        **attrs,
    }


class Tab:
    """The rendered window changes on navigation. Only immediate neighbours are visible."""

    def __init__(self, *pages):
        self.pages = {p["url"]: p for p in pages}
        self.current = pages[0]
        self.opened = []
        self.clicks = []
        self.shots = []

    def open(self, url):
        self.opened.append(url)
        if url not in self.pages:
            raise ValueError("Missing page")
        self.current = self.pages[url]
        return self.current["url"]

    def wait(self, expression):
        pass

    def eval(self, js):
        return self.current.copy()

    def click(self, selector):
        self.clicks.append(selector)
        if "expanded" in self.current:
            self.current.update(body=self.current["expanded"], more=False)

    def png(self, selector):
        self.shots.append(selector)
        return b"png"


class ThreadTests(unittest.TestCase):
    def test_reassemble_numbered_chain_from_middle_beyond_one_window(self):
        pages = [page(100, "Here are my tips", following=101)]
        for n in range(1, 8):
            pages.append(
                page(100 + n, f"{n}/ Tip {n}", prev=99 + n, following=101 + n if n < 7 else None)
            )
        tab = Tab(*pages[4:], *pages[:4])
        capture = thread.capture(tab, link(104))
        self.assertEqual(capture["resolved_url"], link(104))
        self.assertTrue(capture["thread_complete"])
        self.assertEqual([p["url"] for p in capture["posts"]], [p["url"] for p in pages])
        self.assertEqual(
            [p["reply_to"] for p in capture["posts"]], [None, *map(str, range(100, 107))]
        )
        self.assertTrue(all(p["complete"] for p in capture["posts"]))

    def test_expansion_and_full_images_only(self):
        tab = Tab(page(21, "Short", more=True, expanded="Short and complete.", photos=[1, 2]))
        with patch("siftmemo.ocr.transcribe", side_effect=["first", "second"]) as ocr:
            (post,) = thread.capture(tab, link(21))["posts"]
        self.assertEqual(len(tab.clicks), 1)
        self.assertEqual(post["body"], "Short and complete.")
        self.assertEqual(len(set(tab.shots)), 2)
        self.assertEqual(ocr.call_count, 2)
        self.assertEqual(post["image_count"], 2)
        self.assertEqual(
            post["images"], [{"page": 1, "text": "first"}, {"page": 2, "text": "second"}]
        )

    def test_other_authors_are_not_followed(self):
        p = page(8, "One tip")
        p["prev"] = link(7, "someone")
        p["following"] = link(9, "reader")
        tab = Tab(p)
        self.assertEqual(len(thread.capture(tab, link(8))["posts"]), 1)
        self.assertFalse(tab.opened)

    def test_cropped_preview_uses_matching_full_photo_or_aborts(self):
        url = link(81) + "/photo/1"
        post = page(81, "See diagram", photos=[1], full=["/media/Demo"])
        view = dict(url=url, path="/media/Demo")
        with patch("siftmemo.ocr.transcribe", return_value="Complete diagram") as ocr:
            tab = Tab(post, view)
            result = thread.capture(tab, link(81))
            self.assertEqual(tab.opened, [url])
            self.assertEqual(result["posts"][0]["images"][0]["text"], "Complete diagram")
            for wrong in ("/media/Other", "", None):
                with self.assertRaises(ValueError):
                    thread.capture(Tab(post, dict(view, path=wrong)), link(81))
            ocr.assert_called_once()

    def test_media_share_reads_status_and_all_images_even_without_text(self):
        tab = Tab(page(12, "", photos=[1]))
        shared = link(12) + "/photo/1"
        with patch("siftmemo.ocr.transcribe", return_value="Use the original denominator."):
            result = thread.capture(tab, shared)
        self.assertEqual(tab.opened, [link(12)])
        self.assertEqual(result["resolved_url"], shared)
        self.assertEqual(result["posts"][0]["image_count"], 1)

    def test_sequence_labels_also_check_suffixes_and_punctuation(self):
        thread.check_sequence([page(1, "Tip (1/2)"), page(2, "Tip (2/2)")])
        for body in ("2/3遗漏", "2/4: Wrong", "漏掉结尾 1/2", "Last (2/2)", "1/n Some tips"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                thread.check_sequence([page(1, body)])

    def test_missing_ambiguous_or_incomplete_content_never_succeeds(self):
        for row in (
            page(1, ""),
            page(1, "Cut…"),
            page(1, "Cut ..."),
            page(1, "Missing button action", more=True),
            page(1, "No progress", more=True, expanded="No progress"),
            page(1, "原文", blocked=True),
            page(1, "原文", gap=True),
            page(1, "原文", unsupported=True),
            page(1, "原文", photos=[1, 3]),
            page(1, "原文", photos=[2]),
            page(1, "1/3 Missing next"),
            page(1, "1/ Missing next"),
            page(1, "2/2 Missing parent"),
            page(1, "A thread 🧵"),
            page(2, "Wrong tweet"),
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                thread.capture(Tab(row), link(1))

    def test_skip_or_cycle_never_creates_a_thread(self):
        for pages in (
            [page(1, "1/3 A", following=3), page(3, "3/3 C", prev=1)],
            [page(1, "1/2 A", following=2), page(2, "2/3 B", prev=1)],
            [page(1, "1/2 A", following=2), page(2, "2/2 B", prev=3)],
            [page(1, "Intro", following=2), page(2, "Next", prev=1, following=1)],
            [page(1, "A", following=1)],
        ):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                thread.capture(Tab(*pages), link(1))

    def test_do_not_navigate_to_untrusted_page(self):
        for url in ("https://other.test/writer/status/2", "javascript:alert(1)"):
            row = page(1, "1/2 first")
            row["following"] = url
            tab = Tab(row)
            with self.assertRaises(ValueError):
                thread.capture(tab, link(1))
            self.assertFalse(tab.opened)

    def test_limit_and_ocr_failure_abort_without_claiming_completeness(self):
        with patch.object(thread, "_MAX_POSTS", 1), self.assertRaises(ValueError):
            thread.capture(Tab(page(1, "First", following=2)), link(1))
        tab = Tab(page(1, "Tip", photos=[1, 2]))
        with patch("siftmemo.ocr.transcribe", side_effect=["OK", ValueError("OCR")]):
            with self.assertRaises(ValueError):
                thread.capture(tab, link(1))

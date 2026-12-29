import json
import unittest
from unittest.mock import patch

from siftmemo import share


class LinkTests(unittest.TestCase):
    def test_share_copy_keeps_tracking_query_and_ignores_title(self):
        original = "http://xhslink.com/a/aBc09_1?xsec_token=synthetic%2B&from=app"
        raw = f"看完这篇，复制链接 {original}，打开小红书查看！"
        self.assertEqual(share.share_url(raw), original)
        self.assertIsNone(share.post_id(original))
        self.assertEqual(share.platform(original), "xhs")
        url = "https://X.com/i/web/status/1234?s=20#part"
        self.assertEqual(share.share_url(f"看一下（{url}）。"), url)
        self.assertEqual(share.share_url("https://example.org/路径"), "https://example.org/路径")

    def test_known_post_paths(self):
        for url, platform, post in [
            ("https://www.xiaohongshu.com/discovery/item/abc?xsec_token=x", "xhs", "abc"),
            ("https://xiaohongshu.com/explore/ab9/", "xhs", "ab9"),
            ("https://www.xiaohongshu.com/user/profile/user1/abc", "xhs", "abc"),
            ("https://xhslink.com/o/abc", "xhs", None),
            ("http://xhslink.com/abc", "xhs", None),
            ("https://x.com/A_b/status/123/photo/2", "x", "123"),
            ("https://x.com/i/status/9876", "x", "9876"),
            ("https://mobile.twitter.com/i/web/status/789", "x", "789"),
            ("https://twitter.com/name/status/123?s=20", "x", "123"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(share.platform(url), platform)
                self.assertEqual(share.post_id(url), post)
                self.assertEqual(share.share_url(url), url)

    def test_untrusted_or_nonpost_urls_are_never_browser_candidates(self):
        for url in [
            "https://x.com.bad.test/p/status/22",
            "https://example.org/p/status/22?next=https://x.com/p/status/22",
            "https://xhslink.com@bad.test/abc",
            "https://unknown.xiaohongshu.com/explore/abc",
            "https://x.com/%2e%2e/status/123",
            "https://evil.test\\@x.com/name/status/12",
            "https://x.com:4545/name/status/12",
            "ftp://x.com/name/status/12",
            "https://x.com/home",
            "https://t.co/extra/id",
            "https://x.com/a/status/123/likes",
            "https://www.xiaohongshu.com/user/profile/12",
            "https://xiaohongshu.com/explore/../evil",
            "https://xhslink.com/a/../login",
            "https://x.com/u/status/１２",
        ]:
            with self.subTest(url=url):
                self.assertIsNone(share.platform(url))
                self.assertIsNone(share.post_id(url))

    def test_ambiguous_or_unsafe_input_does_not_fall_back_to_general_reader(self):
        for raw in [
            "Title only",
            "https://x.com/name/status/123 https://xhslink.com/item",
            "先看 https://example.org/ 再看 https://x.com/name/status/123",
            "https://xhslink.com/a/demo https://example.org/",
            "https://x.com/name/status/123 https://x.com/name/status/456",
            "https://x.com/home",
            "https://t.co/",
            "https://unknown.xiaohongshu.com/explore/note",
            "https://x.com/a/status/notanid",
            "https://user:secret@x.com/a/status/123",
            "https://xhslink.com/a/../login",
            "https://xiaohongshu.com/login",
            "https://x.com:8080/u/status/2",
            "点开 https://unrelated.example.org/partial",
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                share.share_url(raw)


class StaticTests(unittest.TestCase):
    note = "https://www.xiaohongshu.com/explore/abc"
    short = "https://xhslink.com/a/demo"
    status = "https://x.com/person/status/123"
    body = "逐项检查所示数据，按原表的分母复算。"

    def setUp(self):
        self.fetch = self.enterContext(patch("siftmemo.reader.read_public"))

    def page(self, **changes):
        data = {
            "@type": "SocialMediaPosting",
            "url": self.note,
            "articleBody": self.body,
            **changes,
        }
        return (
            f'<script type="application/ld+json">{json.dumps(data)}</script>'
            f"<article><p>{self.body}</p></article>"
        )

    def test_verified_standalone_text_body_uses_only_article_text(self):
        self.fetch.return_value = (self.note, self.page() + "<footer>Other text</footer>")
        record = share.static_capture(self.short)
        self.fetch.assert_called_once_with(self.short)
        self.assertEqual(record["resolved_url"], self.note)
        self.assertTrue(record["thread_complete"])
        self.assertEqual(
            record["posts"],
            [
                {
                    "url": self.note,
                    "body": self.body,
                    "images": [],
                    "image_count": 0,
                    "complete": True,
                }
            ],
        )

    def test_never_guess_from_headers_placeholders_or_media(self):
        for page in [
            "<title>分享技巧</title><meta name='description' content='A long description'>",
            "<main><h1>分享技巧</h1><p>登录查看更多</p></main>",
            f"<article>{self.body}</article>",
            self.page().split("</script>")[0] + "</script>",
            self.page(url=self.note + "different"),
            self.page().replace("<p>", "<h1>").replace("</p>", "</h1><p>Related</p>"),
            self.page().replace("</p>", " Extra unreported text.</p>"),
            self.page().replace("<p>", "<p hidden>"),
            self.page().replace("<p>", "<p style='display:none'>"),
            self.page().replace("</p>", "</p><button>条目 2/3</button>"),
            self.page(image=["https://example.org/1.png"]),
            self.page(truncated=True),
            self.page(isAccessibleForFree=False),
            self.page().replace("<p>", '<p style="-webkit-line-clamp: 2">'),
            self.page() + '<a data-testid="tweet-text-show-more-link"></a>',
            self.page(articleBody="2/4 A note").replace(self.body, "2/4 A note"),
            self.page() + "<img src='page.png'>",
            self.page() + "<meta property='og:image' content='page.png'>",
            self.page() + "<button>展开全文</button>",
            self.page() + "<p>登录后查看全文</p>",
            self.page() + '<form><h2>登录</h2><input type="password"></form>',
            self.page() + '<div role="dialog" aria-label="Sign in"></div>',
            self.page() + "<button>Show more</button>",
            self.page() + '<div style="background-image: url(cover.png)"></div>',
            self.page().replace(self.body, self.body[:5]),
            self.page() + '<section id="gallery"><div data-src="page.jpg"></div></section>',
            self.page() + "<video></video>",
            self.page().replace(self.body, "另一个帖子"),
            self.page(articleBody="截断的文本…").replace(self.body, "截断的文本…"),
        ]:
            self.fetch.return_value = self.note, page
            with self.subTest(page=page), self.assertRaises(ValueError):
                share.static_capture(self.short)

    def test_incomplete_x_thread_always_requires_browser(self):
        self.fetch.return_value = self.status, self.page(url=self.status)
        with self.assertRaises(ValueError):
            share.static_capture(self.status)

    def test_standalone_x_needs_no_replies_and_no_parent(self):
        page = self.page(url=self.status, commentCount=0)
        self.fetch.return_value = self.status, page
        self.assertEqual(share.static_capture(self.status)["posts"][0]["body"], self.body)
        for values in [dict(commentCount=1), dict(commentCount=0, parentItem="earlier")]:
            self.fetch.return_value = self.status, self.page(url=self.status, **values)
            with self.assertRaises(ValueError):
                share.static_capture(self.status)

    def test_cross_platform_or_changed_ids_cannot_redirect_an_article(self):
        self.fetch.return_value = self.note, self.page()
        for link in [self.status, self.note + "wrong"]:
            with self.subTest(link=link), self.assertRaises(ValueError):
                share.static_capture(link)


class ShortRedirectTests(unittest.TestCase):
    def test_general_redirector_only_opens_a_verified_status(self):
        from siftmemo import capture

        original = "https://t.co/Share_ID"
        final = "https://x.com/writer/status/123?from=test"
        self.assertEqual(share.share_url("看这条 " + original), original)
        with (
            patch("siftmemo.reader.redirect_x", return_value=final),
            patch("siftmemo.capture.static_capture", side_effect=ValueError()),
            patch("siftmemo.browser.capture") as browser,
        ):
            browser.return_value = {
                "resolved_url": final,
                "thread_complete": True,
                "posts": [
                    dict(url=final, body="A full post.", images=[], image_count=0, complete=True)
                ],
            }
            result = capture.read(original)
            browser.assert_called_once_with(final)
            self.assertEqual(result["origin"], original)

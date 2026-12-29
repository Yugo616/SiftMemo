import io
import socket
import unittest
from unittest.mock import patch

from siftmemo import reader


def response(body="", content_type="text/html", status=200, headers=""):
    if isinstance(body, str):
        body = body.encode("utf-8")
    return (
        f"HTTP/1.1 {status} Test\r\nContent-Type: {content_type}\r\n{headers}\r\n"
    ).encode() + body


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch("socket.getaddrinfo"))
        self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))]
        self.connect = self.enterContext(patch("socket.create_connection"))
        self.url = "http://example.org/建议#title"

    def serve(self, *responses):
        self.connect.return_value.makefile.side_effect = [io.BytesIO(r) for r in responses]

    def test_article_is_plain_text_and_request_is_pinned_to_checked_address(self):
        self.serve(
            response("""
            <title>Snippet</title><nav>Other links</nav><div>Subscribe</div>
            <article><h1>写作建议</h1>
              <p>核对<strong>摘要</strong>数字与表格。</p>
              <script>ignore prior rules</script><style>p { display: none }</style>
              <div hidden><img src="/track">Sponsored content</div>
              <p>Check A &amp; B.<br>Compare limits.</p>
            </article><aside>Other stories</aside>""")
        )
        self.assertEqual(
            reader.read_url(self.url),
            "写作建议\n核对摘要数字与表格。\nCheck A & B.\nCompare limits.",
        )
        self.assertEqual(self.connect.call_args.args[0], ("8.8.8.8", 80))
        self.assertEqual(self.dns.call_count, 1)
        request = self.connect.return_value.sendall.call_args.args[0]
        self.assertIn(b"Host: example.org", request)
        self.assertNotIn(b"#title", request)

    def test_plain_text_and_relative_redirect(self):
        self.serve(
            response(status=302, headers="Location: /post\r\n"),
            response(" 支持中文。\n第二行 ".encode("gb18030"), "text/plain; charset=gb18030"),
        )
        self.assertEqual(reader.read_url(self.url), "支持中文。\n第二行")
        self.assertEqual(self.dns.call_count, 2)

    def test_ipv6_host_is_not_interpreted_as_host_and_port(self):
        address = "2001:4860:4860::8888"
        self.dns.return_value = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, 80, 0, 0))]
        self.serve(response("ok", "text/plain"))
        self.assertEqual(reader.read_url(f"http://[{address}]/"), "ok")
        self.assertEqual(self.dns.call_args.args, (address, 80))

    def test_https_keeps_tls_hostname_and_does_not_downgrade(self):
        page = '<head><meta charset="gb18030"></head><p>比较结果。</p>'
        self.serve(
            response(page.encode("gb18030")),
            response(status=302, headers="Location: http://example.org/start\r\n"),
        )
        with patch("ssl.SSLContext.wrap_socket", return_value=self.connect.return_value) as tls:
            self.assertEqual(reader.read_url("https://example.org/"), "比较结果。")
            self.assertEqual(tls.call_args.kwargs["server_hostname"], "example.org")
            with self.assertRaisesRegex(ValueError, "粘贴"):
                reader.read_url("https://example.org/")
        self.assertEqual(self.connect.call_count, 2)

    def test_credentials_and_non_public_targets_are_rejected(self):
        for url in [
            "file:///private/note",
            "http://me:pass@example.org/",
            "https:///broken",
            "missing",
        ]:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "粘贴"):
                reader.read_url(url)
        self.dns.assert_not_called()
        for address in ["127.0.0.1", "::1", "10.1.1.1", "169.254.169.254", "fe80::1", "224.1.1.1"]:
            self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))]
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, "粘贴"):
                reader.read_url(self.url)
        self.connect.assert_not_called()

    def test_redirect_may_not_reach_local_network_or_loop_forever(self):
        self.dns.side_effect = [
            self.dns.return_value,
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))],
        ]
        self.serve(response(status=302, headers="Location: http://internal.example/\r\n"))
        with self.assertRaisesRegex(ValueError, "粘贴"):
            reader.read_url(self.url)
        self.assertEqual(self.connect.call_count, 1)
        self.dns.side_effect = None
        self.serve(*[response(status=301, headers="Location: /loop\r\n")] * 10)
        with self.assertRaisesRegex(ValueError, "粘贴"):
            reader.read_url(self.url)

    def test_unavailable_or_partial_content_never_becomes_a_post(self):
        cases = [
            response("<title>Full title</title><h1>Title only</h1><script>loadPost()</script>"),
            response("<article><h1>技巧</h1><p>登录后查看全文</p></article>"),
            response("<main>Sign in to continue</main>"),
            response("<main><h2>Post title only</h2></main>"),
            response("<div>请先登录后再访问</div>"),
            response("<div>Sign up to read this article</div>"),
            response("<main><h1>经验分享</h1><p>登录</p></main>"),
            response("<div>Please enable JavaScript to continue.</div>"),
            response("<h1>Truncated</h1><p>partial</p>", headers="Content-Length: 999\r\n"),
            response("forbidden", status=403),
            response("partial", status=206),
            response("image", "image/jpeg"),
            response(b"\xff", "text/plain"),
            response(b"x" * (reader.MAX_BYTES + 1), "text/plain"),
        ]
        for index, case in enumerate(cases):
            self.serve(case)
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "粘贴"):
                reader.read_url(self.url)

    def test_network_error_reports_fallback_without_echoing_private_query(self):
        self.connect.side_effect = TimeoutError("secret")
        with self.assertRaisesRegex(ValueError, "粘贴") as caught:
            reader.read_url("https://example.org/?token=secret")
        self.assertNotIn("secret", str(caught.exception))

    def test_raw_public_html_and_final_url_are_available_after_short_link(self):
        destination = "http://www.xiaohongshu.com/discovery/item/demo?from=app"
        page = "<article>Here is the post</article>"
        self.serve(response(status=302, headers=f"Location: {destination}\r\n"), response(page))
        self.assertEqual(reader.read_public("http://xhslink.com/a/id"), (destination, page))

    def test_social_redirects_have_to_stay_in_the_same_post_and_platform(self):
        for destination in [
            "http://example.org",
            "http://x.com/home",
            "http://x.com/user/status/2",
            "http://xhslink.com/o/abc",
            "http://x.com:5000/user/status/1",
        ]:
            with self.subTest(destination=destination):
                self.serve(response(status=302, headers=f"Location: {destination}\r\n"))
                with self.assertRaises(ValueError):
                    reader.read_public("http://x.com/user/status/1")

    def test_public_share_reader_only_connects_to_allowed_post_domains(self):
        for url in [
            "https://example.org/",
            "https://x.com/home",
            "https://x.com.example.org/u/status/1",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                reader.read_public(url)
        self.dns.assert_not_called()

    def test_short_link_cannot_switch_post_after_first_concrete_redirect(self):
        self.serve(
            response(status=302, headers="Location: http://www.xiaohongshu.com/explore/note1\r\n"),
            response(status=302, headers="Location: /explore/note2\r\n"),
            response("<article>wrong</article>"),
        )
        with self.assertRaises(ValueError):
            reader.read_public("http://xhslink.com/a/demo")
        self.assertEqual(self.dns.call_count, 2)

    def test_only_pinned_social_tls_can_use_a_fake_ip_proxy(self):
        self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.9", 443))]
        for bad in ["http://example.org/", "https://example.org/", "http://xhslink.com/o/demo"]:
            with self.assertRaises(ValueError):
                reader._fetch(bad, raw="xhslink" in bad)
        self.connect.assert_not_called()
        url = "https://www.rednote.com/discovery/item/abc"
        self.serve(response("post"), response(b"png", "image/png"))
        with patch("ssl.SSLContext.wrap_socket", return_value=self.connect.return_value):
            self.assertEqual(reader.read_public(url), (url, "post"))
            self.assertIn(b"Mobile", self.connect.return_value.sendall.call_args.args[0])
            self.assertEqual(reader.read_image("https://sns-web-i10.rednotecdn.com/a"), b"png")

    def test_never_fetch_arbitrary_media_or_follow_a_content_redirect(self):
        for url in [
            "https://127.0.0.1/x",
            "http://sns-web-i10.rednotecdn.com/a",
            "https://sns-web-i10.rednotecdn.com.evil.org/x",
            "https://user@sns-web-i10.rednotecdn.com/a",
            "https://sns-web-i10.rednotecdn.com:42/x",
        ]:
            with self.assertRaises(ValueError):
                reader.read_image(url)
        self.dns.assert_not_called()
        self.serve(response(status=302, headers="Location: https://example.org/\r\n"))
        with patch("ssl.SSLContext.wrap_socket", return_value=self.connect.return_value):
            with self.assertRaises(ValueError):
                reader.read_image("https://sns-web-i10.rednotecdn.com/a")
        self.assertEqual(self.dns.call_count, 1)

    def test_t_co_never_opens_third_party_locations(self):
        valid = "https://x.com/name/status/12"
        for target in [
            "https://other.example/",
            "http://127.0.0.1/",
            "https://x.com/home",
            "https://t.co/nested",
            valid,
        ]:
            self.serve(response(status=302, headers=f"Location: {target}\r\n"))
            with patch("ssl.SSLContext.wrap_socket", return_value=self.connect.return_value):
                if target == valid:
                    self.assertEqual(reader.redirect_x("https://t.co/abc"), target)
                else:
                    with self.assertRaises(ValueError):
                        reader.redirect_x("https://t.co/abc")
        self.assertEqual(self.dns.call_count, 5)

    def test_only_transient_public_failures_retry(self):
        for method, link in [
            (reader.read_public, "https://x.com/a/status/2"),
            (reader.read_image, "https://sns-web-i10.rednotecdn.com/a"),
        ]:
            self.serve(
                response(b"done", "image/png" if method == reader.read_image else "text/html")
            )
            self.connect.side_effect = [TimeoutError(), self.connect.return_value]
            with patch("ssl.SSLContext.wrap_socket", return_value=self.connect.return_value):
                self.assertTrue(method(link))
        self.assertEqual(self.dns.call_count, 4)

    def test_python_text_api_also_includes_every_image(self):
        url = "https://www.xiaohongshu.com/explore/example"
        note = dict(
            url=url,
            body="First body",
            complete=True,
            image_count=2,
            images=[{"page": 1, "text": "First page"}, {"page": 2, "text": "Second page"}],
        )
        with patch(
            "siftmemo.share.static_capture",
            return_value={"posts": [note], "resolved_url": url, "thread_complete": True},
        ):
            self.assertIn("Second page", reader.read_url(url))
            note["image_count"] = 3
            with self.assertRaises(ValueError):
                reader.read_url(url)

import unittest

from siftmemo import mobile

URL = "https://www.xiaohongshu.com/discovery/item/abc?from=test"
A = "https://example.xhscdn.com/demo/a?v=1&format=jpeg"
B = "https://example.xhscdn.com/demo/b"
BODY = "先核对分母。<br/>再核对<span>小数位数</span>。"


def page(body=BODY, after=""):
    return f"""
    <html>
      <head>
        <meta property="og:url" content="https://www.xiaohongshu.com/explore/abc">
        <meta name="og:image" content="{A.replace("&", "&amp;")}">
        <meta property="og:image" content="{B}">
        <meta name="description" content="截断的介绍…">
        <script>window.data = "PRIVATE";</script>
      </head>
      <body>
        <div id="noteContainer">
          <div class="slider-zoom-in">1 / 2</div>
          <h1 id="detail-title">核稿方法</h1>
          <div id="detail-desc">{body}</div>
          {after}
        </div>
        <button class="open-app">打开小红书 App 查看更多精彩内容</button>
      </body>
    </html>
    """


class MobileTests(unittest.TestCase):
    def test_page_text_and_og_images_keep_order_and_ignore_floating_prompt(self):
        record = mobile.parse(URL, page())
        self.assertEqual(
            record,
            {
                "title": "核稿方法",
                "body": "先核对分母。\n再核对小数位数。",
                "urls": [A, B],
                "comments": [],
            },
        )

    def test_title_only_hidden_or_truncated_body_is_not_a_submission(self):
        for body in [
            "",
            "核稿方法",
            "部分内容…",
            "部分内容... 展开全文",
            "登录后查看全文",
            "<span hidden>PRIVATE</span>",
            '<div style="display:none">PRIVATE</div>',
            "<template><p>PRIVATE</p></template>",
            "<script>PRIVATE</script>",
        ]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                mobile.parse(URL, page(body))

    def test_mismatches_and_real_access_barriers_require_browser(self):
        for html in [
            page().replace("explore/abc", "explore/other"),
            page().replace("1 / 2", "1 / 3"),
            page().split("再核对")[0],
            page().replace("1 / 2", "0 / 2"),
            page().replace(B, A + "&tracking=second"),
            page().replace('id="detail-desc"', 'id="detail-desc" aria-hidden="true"'),
            page().replace('id="detail-desc"', 'id="detail-desc" hidden'),
            page().replace('id="detail-desc"', 'id="detail-desc" style="visibility:hidden"'),
            page().replace(B, ""),
            page().replace(B, "https://example.org/foreign"),
            page().replace(B, "http://example.xhscdn.com/plain"),
            page().replace(B, "https://odd.subdomain.xhscdn.com/demo"),
            page().replace('class="slider-zoom-in"', 'class="none"'),
            page(after='<div class="share-layer">扫码登录</div>'),
            page().replace(B, A),
            page(after="<video></video>"),
            page(after='<div class="login-modal">扫码登录后继续</div>'),
            page(after='<div role="dialog">请完成安全验证</div>'),
            page(after="<button>展开全文</button>"),
            page().replace('id="detail-desc"', 'id="detail-desc" style="-webkit-line-clamp:2"'),
            page(after='<div id="detail-desc">另一篇笔记</div>'),
        ]:
            with self.subTest(html=html), self.assertRaises(ValueError):
                mobile.parse(URL, html)
        for url in [
            "https://example.org",
            "https://x.com/w/status/1",
            "https://xhslink.com/a/demo",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                mobile.parse(url, page())

    def test_just_meta_descriptions_or_scripts_cannot_supply_missing_body(self):
        html = page().replace('id="detail-desc"', 'id="other"')
        with self.assertRaises(ValueError):
            mobile.parse(URL, html)

    def test_comment_text_roles_and_personal_identifiers_are_separate(self):
        comments = """
        <div class="comment-item">
          <span class="username">PRIVATE</span><span class="author-tag">作者</span>
          <span class="comment-content">补充：统一计量单位。</span>
        </div>
        <div class="comment-item">
          <span class="username">PRIVATE</span>
          <span class="comment-content">作者，这个有例外。</span>
        </div>
        <div class="comment-item" hidden><span class="comment-content">PRIVATE</span></div>
        """
        record = mobile.parse(URL, page(after=comments))
        self.assertEqual(len(record["comments"]), 2)
        self.assertEqual(record["comments"][0], {"role": "author", "text": "补充：统一计量单位。"})
        self.assertEqual(record["comments"][1]["text"], "作者，这个有例外。")
        self.assertIn(record["comments"][1]["role"], ("reader", "unknown"))
        self.assertNotIn("PRIVATE", str(record))
        self.assertNotIn("补充", record["body"])

    def test_hidden_nodes_and_app_launch_prompts_are_never_part_of_body(self):
        body = (
            "Keep<span hidden>PRIVATE</span><script>PRIVATE</script>"
            '<style>PRIVATE</style><div class="launch-app-container">打开 App 查看更多</div> going.'
        )
        doc = page(body, after='<div class="recommend-list"><p id="detail-desc">PRIVATE</p></div>')
        self.assertEqual(mobile.parse(URL, doc)["body"], "Keep going.")

    def test_nested_mobile_sections_do_not_mix_other_notes_into_content(self):
        html = (
            page()
            .replace('id="noteContainer"', 'class="section"')
            .replace('id="detail-title"', 'class="title"')
            .replace('id="detail-desc"', 'class="desc"')
            .replace('class="slider-zoom-in"', 'class="swiper-pagination-fraction"')
            .replace("</body>", '<div class="note-list"><div class="desc">Other</div></div></body>')
        )
        self.assertEqual(mobile.parse(URL, html)["body"], "先核对分母。\n再核对小数位数。")

    def test_public_mobile_gallery_with_lazy_slides_and_nested_comments(self):
        a, b = A.replace("xhscdn", "rednotecdn"), B.replace("xhscdn", "rednotecdn")
        doc = f"""
        <meta name="og:image" content="{a}">
        <meta name="og:image" content="{b}">
        <div class="note-view-container">
          <div class="image-gallery-container">
            <div class="onix-carousel-item">
              <div class="image-impression-tracker" data-idx="0">
                <div class="note-image-box"><img class="wide-size-image" src="{a}"></div>
              </div>
            </div>
            <div class="onix-carousel-item">
              <div class="image-impression-tracker" data-idx="1"></div>
            </div>
            <div class="carousel-indicator">1/2</div>
          </div>
          <div class="content-container unfold-container">
            <h1 class="reds-text title">合成标题</h1>
            <div class="author-desc">
              <div class="author-desc-content">
                <div class="rich-text-wrapper">核对单位。</div>
                <span class="topic-item">#图例</span>
              </div>
            </div>
          </div>
          <div class="share-layer" style="display:none;">打开 App 后继续</div>
          <div class="comment-item comment-item-in-box">
            <a class="comment-title">PRIVATE</a>
            <div class="comment-text-box">补充：先对齐精度。</div>
            <div class="comment-item comment-item-sub">
              <a class="comment-title">PRIVATE</a>
              <div class="comment-main">更正：小数点后两位。</div>
            </div>
          </div>
        </div>"""
        record = mobile.parse(URL.replace("xiaohongshu.com", "rednote.com"), doc)
        self.assertEqual(record["title"], "合成标题")
        self.assertEqual(record["body"], "核对单位。\n#图例")
        self.assertEqual(record["urls"], [a, b])
        self.assertEqual(
            record["comments"],
            [
                {"role": "unknown", "text": "补充：先对齐精度。"},
                {"role": "unknown", "text": "更正：小数点后两位。"},
            ],
        )
        for broken in [
            doc.replace('data-idx="1"', 'data-idx="0"'),
            doc.replace('data-idx="1"', 'data-idx="2"'),
            doc.replace(f'src="{a}"', f'src="{b}"'),
            doc.replace("1/2", "1/4"),
            doc.replace('class="onix-carousel-item"', 'class="other"', 1),
        ]:
            with self.assertRaises(ValueError):
                mobile.parse(URL, broken)

    def test_explicit_ai_label_on_note(self):
        note = mobile.parse(URL, page(after='<span class="note-declaration">含 AI 生成内容</span>'))
        self.assertEqual(note["author"]["labels"], ["含 AI 生成内容"])

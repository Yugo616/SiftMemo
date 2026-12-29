"""Parse public, visible Xiaohongshu HTML. Never evaluate scripts or infer hidden text."""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .reader import _BLOCK, _GATE, _VOID
from .selection import require
from .share import platform, post_id

_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "footer", "aside"}
_HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:;|$)", re.I)
_CUT = re.compile(r"(?:…|\.{3}|展开(?:全文|更多)?|查看全文|阅读全文|显示更多|未完待续)\s*$", re.M)
_BLOCKED = re.compile(r"笔记不存在|该笔记已删除|当前笔记暂时无法浏览|扫码登录|安全验证|验证码登录")


def _clean(parts):
    return "\n".join(" ".join(line.split()) for line in "".join(parts).splitlines() if line.strip())


def _image(url):
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlsplit(url)
    require(
        parsed.scheme == "https"
        and parsed.hostname
        and parsed.hostname == parsed.netloc.lower()
        and re.fullmatch(r"[a-z0-9-]+\.(?:xhscdn|rednotecdn)\.com", parsed.hostname)
        and parsed.path not in ("", "/")
        and not re.search(r"[\s\\]", url),
        "小红书配图链接缺失或无法确认来源",
    )
    return url


class _Page(HTMLParser):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.stack = []
        self.field = None
        self.comment = None
        self.fields = {}
        self.images = []
        self.comments = []
        self.counts = []
        self.in_note = False
        self.slides = 0
        self.indexes = []
        self.first = ""

    def _identity(self, url):
        require(platform(url) == "xhs" and post_id(url) == self.key, "原帖与分享链接不符")

    def _start(self, tag, attr):
        names = set((attr.get("class") or "").split())
        names.add(attr.get("id"))
        style = attr.get("style") or ""
        if (
            self.field is False
            or tag in _SKIP
            or "hidden" in attr
            or attr.get("aria-hidden") == "true"
            or _HIDDEN.search(style)
            or names.intersection(
                {
                    "recommend-list",
                    "related-notes",
                    "recommendations",
                    "note-list",
                    "note-card",
                    "launch-app-container",
                    "open-app-btn",
                }
            )
        ):
            self.field = False
            return
        if names.intersection({"section", "content-container"}):
            self.in_note = True
        if tag == "meta":
            name = (attr.get("property") or attr.get("name") or "").lower()
            value = (attr.get("content") or "").strip()
            if name == "og:image":
                self.images.append(_image(value))
            elif name == "og:url":
                self._identity(value)
            elif name == "og:video":
                raise ValueError("笔记含未读取的视频")
        elif tag == "link" and attr.get("rel") == "canonical":
            self._identity(attr.get("href"))
        elif "onix-carousel-item" in names:
            self.slides += 1
        elif "image-impression-tracker" in names:
            self.indexes.append(attr.get("data-idx"))
        elif tag == "img" and "wide-size-image" in names:
            self.first = _image(attr.get("src") or "")
        elif tag == "video":
            raise ValueError("笔记含未读取的视频")
        elif names.intersection({"login-modal", "login-mask", "verify-modal", "captcha-modal"}):
            raise ValueError("小红书正文需要登录或验证")
        elif tag == "dialog" or attr.get("role") == "dialog" or "share-layer" in names:
            self.field = self.fields.setdefault("dialog", [])
        elif names.intersection({"comment-item", "reply-item"}):
            self.comment = {"text": [], "badge": []}
            self.comments.append(self.comment)
            self.field = None
        elif self.comment is not None:
            if names.intersection(
                {"comment-content", "reply-content", "comment-text-box", "comment-main"}
            ):
                self.field = self.comment["text"]
            elif names.intersection({"author-tag", "author-label"}):
                self.field = self.comment["badge"]
        elif names.intersection({"detail-desc", "note-desc", "author-desc-content"}) or (
            self.in_note and "desc" in names
        ):
            require("body" not in self.fields, "页面有多个正文，无法核对目标笔记")
            self.field = self.fields["body"] = []
        elif names.intersection({"detail-title", "note-title"}) or (
            self.in_note and "title" in names
        ):
            self.field = self.fields["title"] = []
        elif names.intersection(
            {"slider-zoom-in", "swiper-pagination-fraction", "carousel-indicator"}
        ):
            self.field = []
            self.counts.append(self.field)
        elif names.intersection({"note-declaration", "note-disclaimer"}):
            self.field = self.fields.setdefault("disclosure", [])
        elif tag == "button":
            self.field = self.fields.setdefault("buttons", [])
        elif tag in _BLOCK:
            self.handle_data("\n")

        if self.field is self.fields.get("body") and self.field is not None:
            require("line-clamp" not in style, "小红书正文可能被截断")

    def handle_starttag(self, tag, attrs):
        previous = self.field, self.comment, self.in_note
        self._start(tag, dict(attrs))
        if tag in _VOID:
            self.field, self.comment, self.in_note = previous
        else:
            self.stack.append((tag, *previous))

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            if tag in _BLOCK or tag == "button":
                self.handle_data("\n")
            _, self.field, self.comment, self.in_note = self.stack.pop()

    def handle_data(self, data):
        if isinstance(self.field, list):
            self.field.append(data)


def parse(resolved_url: str, html: str) -> dict:
    key = post_id(resolved_url)
    require(platform(resolved_url) == "xhs" and key, "请先打开小红书原帖")
    page = _Page(key)
    page.feed(html)
    page.close()
    require(not page.stack, "小红书页面未加载完整")
    fields = {k: _clean(v) for k, v in page.fields.items()}
    title, body = fields.get("title", ""), fields.get("body", "")
    require(body and body != title, "小红书正文缺失或只有标题")
    dialog = fields.get("dialog", "")
    require(
        not _GATE.search(body) and not _BLOCKED.search(body + dialog) and not _GATE.search(dialog),
        "小红书正文需要登录或验证",
    )
    require(
        not _CUT.search(body) and not _CUT.search(fields.get("buttons", "")), "小红书正文可能被截断"
    )
    paths = [urlsplit(url).path for url in page.images]
    require(paths and len(set(paths)) == len(paths), "小红书图片缺失或重复")
    require(
        page.counts or page.slides or page.indexes or (len(paths) == 1 and page.first),
        "小红书配图缺少可核对的页数",
    )
    if page.slides:
        require(page.slides == len(paths), "小红书图集页数与配图不符")
    if page.indexes:
        require(page.indexes == list(map(str, range(len(paths)))), "小红书配图序号不连续")
    if page.first:
        require(urlsplit(page.first).path == paths[0], "小红书封面与首图不符")
    for fragments in page.counts:
        count = re.fullmatch(r"\s*([0-9]+)\s*/\s*([0-9]+)\s*", _clean(fragments))
        require(
            count and 0 < int(count[1]) <= int(count[2]) == len(page.images), "小红书配图页数不符"
        )
    comments = []
    for row in page.comments:
        text = _clean(row["text"])
        if text and not (_GATE.search(text) or _BLOCKED.search(text) or _CUT.search(text)):
            role = "author" if _clean(row["badge"]) == "作者" else "unknown"
            comments.append(dict(role=role, text=text))
    result = dict(title=title, body=body, urls=page.images, comments=comments)
    if fields.get("disclosure"):
        result["author"] = {"labels": fields["disclosure"].splitlines()}
    return result

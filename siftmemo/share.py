"""Resolve a single share and accept static text only with corroborating page evidence."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from . import reader

_X = {"x.com", "twitter.com", "www.x.com", "www.twitter.com", "mobile.x.com", "mobile.twitter.com"}
_XHS = {
    "www.xiaohongshu.com",
    "xiaohongshu.com",
    "m.xiaohongshu.com",
    "www.rednote.com",
    "rednote.com",
}
_SHORT = {"xhslink.com", "www.xhslink.com"}
_SOCIAL_DOMAINS = {name for name in (_X | _XHS | _SHORT | {"t.co"}) if name.count(".") == 1}
_STATUS = re.compile(r"/(?:[A-Za-z0-9_]+|i/web)/status/([0-9]+)(?:/(?:photo|video)/[0-9]+)?/?")
_NOTE = re.compile(r"/(?:explore|discovery/item|user/profile/[A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)/?")
_LINK = re.compile(r"""https?://[^\s<>"'`“”‘’、，。；！？【】（）]+""", re.I)


def _identify(url):
    if not isinstance(url, str):
        return None, None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None, None
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.netloc.lower() != parsed.hostname
        or re.search(r"[\s\x00-\x1f\x7f\\]", url)
    ):
        return None, None
    host, path = parsed.hostname, parsed.path
    if host == "t.co" and re.fullmatch(r"/[A-Za-z0-9_-]+/?", path):
        return "x", None
    if host in _X and (match := _STATUS.fullmatch(path)):
        return "x", match[1]
    if host in _XHS and (match := _NOTE.fullmatch(path)):
        return "xhs", match[1]
    if host in _SHORT and re.fullmatch(r"/(?:[ao]/)?[A-Za-z0-9_-]+/?", path):
        return "xhs", None
    return None, None


def platform(url: str) -> str | None:
    return _identify(url)[0]


def post_id(url: str) -> str | None:
    return _identify(url)[1]


def share_url(raw: str) -> str:
    """Discard surrounding share copy. Never treat promotional text as the post."""
    raw = raw.strip()
    urls = [s.rstrip(".,!?;)]}") for s in _LINK.findall(raw)]
    if len(set(urls)) != 1:
        raise ValueError("请只提供一篇帖子的分享链接")
    if platform(urls[0]):
        return urls[0]
    if len(urls) == 1 and not re.search(r"[\s\\]", raw):
        parsed = urlsplit(raw)
        host = parsed.hostname or ""
        if host == "t.co":
            raise ValueError("请复制跳转后的 X 帖子链接")
        if (
            parsed.scheme in ("http", "https")
            and host
            and parsed.username is None
            and ".".join(host.rstrip(".").split(".")[-2:]) not in _SOCIAL_DOMAINS
        ):
            return raw
    raise ValueError("请提供单篇小红书笔记或 X 帖子的分享链接")


class _PostPage(reader._Body):
    """A headline, a search card and an Open Graph description cannot prove completeness."""

    def __init__(self):
        super().__init__()
        self.linked_data = False
        self.items = []
        self.requires_browser = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        attr = dict(attrs)
        if tag == "script":
            self.linked_data = attr.get("type") == "application/ld+json"
        if tag in ("img", "picture", "video", "audio", "iframe", "canvas", "form", "dialog") or (
            tag == "meta"
            and re.search(r"image|video", attr.get("property") or attr.get("name") or "", re.I)
        ):
            self.requires_browser = True
        if (
            re.search(r"line-clamp|background(?:-image)?:", attr.get("style") or "", re.I)
            or attr.get("data-testid") == "tweet-text-show-more-link"
            or attr.get("role") == "dialog"
            or attr.get("type") == "password"
            or "data-src" in attr
        ):
            self.requires_browser = True

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "script":
            self.linked_data = False

    def handle_data(self, data):
        if not self.heading:
            super().handle_data(data)
        if self.linked_data:
            try:
                obj = json.loads(data)
            except (ValueError, RecursionError):
                return
            if isinstance(obj, dict) and obj.get("@type") in (
                "SocialMediaPosting",
                "DiscussionForumPosting",
            ):
                self.items.append(obj)


_INCOMPLETE = re.compile(
    r"展开|阅读全文|查看全文|显示更多|登[录錄]|下一页|下篇|未完待续|"
    r"show more|read more|sign in|log in|thread\b|🧵|\d+/\d+|(?:…|\.{3})\s*$",
    re.I | re.M,
)


class PartialRead(ValueError):
    def __init__(self, reason, *, resolved_url, detail=None, **counts):
        super().__init__(detail or reason)
        self.scope = dict(reason=reason, resolved_url=resolved_url, **counts)


def _gallery(note, resolved, allow_vision, model):
    from . import ocr, vision

    links = note["urls"]
    if not 0 < len(links) <= 100:
        raise ValueError("图片总数无法确认")
    images = []
    usage = []
    try:
        total = 0
        pages = []
        # Keep only a small number of network requests in flight. Preserve DOM order.
        with ThreadPoolExecutor(max_workers=3) as pool:
            for start in range(0, len(links), 3):
                for data in pool.map(reader.read_image, links[start : start + 3]):
                    total += len(data)
                    if total > 96 * 1024 * 1024:
                        raise ValueError("配图体积过大")
                    if allow_vision:
                        pages.append(data)
                    else:
                        images.append({"page": len(images) + 1, "text": ocr.transcribe_image(data)})
        if allow_vision:
            images, usage = vision.read(pages, model=model)
    except ValueError as exc:
        raise PartialRead(
            "images",
            resolved_url=resolved,
            images=exc.completed if isinstance(exc, vision.Unreadable) else len(images),
            expected_images=len(links),
            expected_posts=1,
        ) from None
    post = dict(
        url=resolved,
        body=note["body"],
        title=note["title"],
        images=images,
        image_count=len(links),
        complete=True,
    )
    return dict(
        resolved_url=resolved,
        posts=[post],
        thread_complete=True,
        comments=note["comments"],
        author=note.get("author", {}),
        vision_usage=usage,
    )


def static_capture(url: str, *, allow_vision=False, model=None) -> dict:
    """Only corroborated posts may bypass a rendered browser check."""
    site = platform(url)
    if not site:
        raise ValueError("不支持的分享链接")
    address = urlsplit(url)._replace(scheme="https").geturl()
    if site == "x" and post_id(url) is None:
        address = reader.redirect_x(address)
    resolved, html = reader.read_public(address)
    key = post_id(resolved)
    if not key or platform(resolved) != site or post_id(url) not in (None, key):
        raise ValueError("分享链接未打开对应帖子")
    if site == "xhs" and "og:image" in html.lower():
        from . import mobile

        try:
            note = mobile.parse(resolved, html)
        except ValueError:
            raise PartialRead("truncated", resolved_url=resolved) from None
        return _gallery(note, resolved, allow_vision, model)
    page = _PostPage()
    visible = page.extract(html)
    all_text = "\n".join("".join(fragments) for fragments in page.parts.values())
    if (
        page.requires_browser
        or len(page.items) != 1
        or reader._GATE.search(all_text)
        or _INCOMPLETE.search(all_text)
    ):
        raise ValueError("静态页面缺少完整正文或有待核对的媒体、串帖")
    item = page.items[0]
    body = item.get("articleBody")
    link = item.get("url")
    if (
        not isinstance(link, str)
        or _identify(link) != (site, key)
        or not isinstance(body, str)
        or not body.strip()
        or body.strip() == item.get("headline")
        or item.get("isAccessibleForFree", True) is not True
        or " ".join(body.split()) != " ".join(visible.split())
        or any(
            item.get(k)
            for k in ("image", "video", "audio", "parentItem", "isPartOf", "hasPart", "truncated")
        )
        or (
            site == "x" and (type(item.get("commentCount")) is not int or item["commentCount"] != 0)
        )
    ):
        raise ValueError("无法核对静态帖子的正文或串帖完整性")
    post = {"url": resolved, "body": body.strip(), "images": [], "image_count": 0, "complete": True}
    return {"resolved_url": resolved, "posts": [post], "thread_complete": True}

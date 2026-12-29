"""One intake gate for public pages, local rendering and Codex browser handoffs."""

import re
from urllib.parse import urlsplit

from . import reader, signals
from .selection import require, text
from .share import PartialRead, platform, post_id, share_url, static_capture


class Incomplete(ValueError):
    """Host should try its browser, not submit a fragment."""

    def __init__(self, message, origin, scope):
        super().__init__(message)
        self.origin = origin
        self.scope = scope


_BLOCKED = re.compile(
    r"笔记暂时无法浏览|你访问的页面不见了|笔记已被?删除|笔记不存在|"
    r"^(?:请先)?登录小红书|登录后体验更多内容|log in to see posts|"
    r"this (?:post|tweet) was deleted|this account.s posts are protected|"
    r"登录(?:即|才)?可?查看|登录后继续|验证码登录|请完成安全验证|"
    r"this (?:post|tweet) is unavailable|these posts are protected|"
    r"something went wrong[. ]+try reloading|^you.re rate limited|"
    r"^(?:log in to x|sign up for x|登录小红书|扫码登录|show this thread)$",
    re.I | re.M,
)
_EXPAND = (
    r"(?:展开(?:全文|更多)?|查看全文|阅读全文|显示更多|未完待续|"
    r"\b(?:show more|read more|view more|see more|continue reading|to be continued))\s*$"
)
_TRUNCATED = re.compile(r"(?:…|\.{3})\s*$|" + _EXPAND, re.I | re.M)
# A screenshot can contain intermediate console progress lines ending in "...".
# Still reject a cut-off final line and any visible expansion control.
_IMAGE_TRUNCATED = re.compile(r"(?:…|\.{3})\s*\Z|" + _EXPAND, re.I | re.M)
_REF_IMAGE = re.compile(r"(?:见图|如图|看图|图中|配图|左滑|右滑)")
_IMAGE_NUMBER = re.compile(
    r"(?:图\s*([一二三四五六七八九十0-9]{1,3})|第\s*([一二三四五六七八九十0-9]{1,3})\s*张图)"
)
_SHARE_PARAM = re.compile(
    r"(?i)([?&](?:xsec_token|share_id|shareredid|access_token|token)=)[^\s&#]+"
)
_MAX_PARTS = 100
_NEEDS_COMMENT = re.compile(
    r"(?:详见|见|方法在|(?:完整)?步骤[在看]|补充在|更正(?:见|在)|关键.{0,8}在)(?:置顶)?评论|"
    r"(?:评论区|置顶评论).{0,6}(?:完整步骤|补充说明|具体方法|更正)|"
    r"(?:instructions|correction|steps) in (?:the )?(?:comments|replies)",
    re.I,
)


def _body(post):
    body = post.get("body")
    require(isinstance(body, str) and post.get("complete") is True, "正文尚未完整展开")
    body = body.strip()
    require(not body or body != post.get("title"), "仅取得标题")
    require(not reader._GATE.search(body) and not _BLOCKED.search(body), "帖子缺失或需要登录")
    require(not _TRUNCATED.search(body), "正文仍有截断或展开提示")
    return body


def _images(post):
    images, count = post.get("images"), post.get("image_count")
    require(
        isinstance(images, list) and type(count) is int and count == len(images) <= _MAX_PARTS,
        "配图未读全，请按原帖页码补齐",
    )
    for page, image in enumerate(images, 1):
        require(
            isinstance(image, dict) and type(image.get("page")) is int and image["page"] == page,
            f"配图第 {page} 页缺失或顺序不符",
        )
        if image.get("no_text") is True and set(image) == {"page", "no_text"}:
            continue
        require(
            set(image) == {"page", "text"} and text(image["text"]),
            f"配图第 {page} 页需要核对文字",
        )
        content = image["text"].strip()
        require(
            not reader._GATE.search(content)
            and not _BLOCKED.search(content)
            and not _IMAGE_TRUNCATED.search(content),
            f"配图第 {page} 页被遮挡或文字不完整",
        )
        yield page, content


def _number(value):
    if value.isascii():
        return int(value)
    digits = "〇一二三四五六七八九"
    if len(value) == 1 and value in digits:
        return digits.index(value)
    first, sep, last = value.partition("十")
    require(
        sep and len(first) <= 1 and len(last) <= 1 and first in digits and last in digits,
        "无法核对配图页码",
    )
    return (digits.index(first) or 1) * 10 + digits.index(last)


def _media_links(urls, count):
    for url in urls:
        match = re.search(r"/(photo|video)/([0-9]+)/?$", urlsplit(url).path)
        if match:
            require(
                match[1] == "photo" and 0 < int(match[2]) <= count, "分享指向未读取的图片或视频"
            )


def _author(url):
    return urlsplit(url).path.split("/")[1].lower()


def validate(origin, record, via):
    """Require evidence of coverage before writing any source or starting a model."""
    require(isinstance(record, dict), "缺少阅读记录")
    require(not record.get("missing"), "仍有未读取的内容")
    site = platform(origin)
    resolved, posts = record.get("resolved_url"), record.get("posts")
    target = post_id(resolved)
    require(
        site and platform(resolved) == site and target and post_id(origin) in (None, target),
        "未打开原帖，请检查跳转和登录状态",
    )
    require(
        record.get("thread_complete") is True
        and isinstance(posts, list)
        and 0 < len(posts) <= _MAX_PARTS
        and (site == "x" or len(posts) == 1),
        "串帖未读全或混入其他笔记",
    )
    count = record.get("post_count", len(posts))
    require(type(count) is int and count == len(posts), "帖子数量不一致")
    segments, index, seen = [], [], set()
    prev = author = None
    for n, post in enumerate(posts, 1):
        require(isinstance(post, dict), "缺少帖子")
        url = post.get("url")
        key = post_id(url)
        require(platform(url) == site and key and key not in seen, "帖子重复或链接不匹配")
        if site == "x":
            author = author or _author(url)
            require(
                author == _author(url)
                and (len(posts) == 1 or author != "i")
                and post.get("reply_to") == prev,
                "无法确认同一作者的连续串帖",
            )
        seen.add(key)
        prev = key
        body = _body(post)
        images = list(_images(post))
        image_only = images and (
            site == "x" or len(images) > 1 or (via == "codex" and post.get("image_body") is True)
        )
        require(body or image_only, "缺少可确认的正文或配图文字")
        if site == "xhs":
            require(post["image_count"] or not _REF_IMAGE.search(body), "正文提到配图但未读到")
            for match in _IMAGE_NUMBER.finditer(body):
                require(_number(match[1] or match[2]) <= post["image_count"], "正文提到缺失的配图")
        else:
            _media_links((origin, resolved, url) if key == target else (url,), post["image_count"])
        if body:
            segments.append(f"[Post {n}]\n{body}" if len(posts) > 1 else body)
        for page, transcription in images:
            segments.append(f"[Post {n}, image {page}/{post['image_count']}]\n{transcription}")
        index.append(
            {
                "url": url,
                "image_count": post["image_count"],
                "text_pages": [p for p, _ in images],
                "reply_to": post.get("reply_to"),
            }
        )
    require(target in seen, "缺少链接对应的原帖")
    if site == "x":
        from .thread import check_sequence

        check_sequence(posts)
    source = "\n\n".join(segments)
    comments = record.get("comments", [])
    clues = signals.review(comments, record.get("author", {}))
    if _NEEDS_COMMENT.search(source):
        additions = signals.author_steps(comments)
        require(
            additions
            and not any(
                _TRUNCATED.search(a) or _BLOCKED.search(a) or reader._GATE.search(a)
                for a in additions
            ),
            "缺少原作者在评论中指明的关键补充",
        )
        source += "\n\n[Author follow-up]\n" + "\n".join(additions)
    require("\x00" not in source and len(source.encode()) <= reader.MAX_BYTES, "正文无效或过大")
    return {
        "text": _SHARE_PARAM.sub(r"\1[redacted]", source),
        "origin": origin,
        "capture": {
            "via": via,
            "resolved_url": resolved,
            "posts": index,
            "missing": [],
            "comments_checked": min(len(comments), 24) if isinstance(comments, list) else 0,
            "signals": clues,
            "vision_usage": record.get("vision_usage", []) if via in ("static", "browser") else [],
            "shared": via == "codex" or record.get("shared") is True,
        },
    }


def handoff(record):
    require(isinstance(record, dict) and text(record.get("origin")), "请附上最初分享的链接")
    require("post_count" in record, "请核对串帖总数")
    return validate(share_url(record["origin"]), record, "codex")


def read(raw, *, browser="auto", allow_vision=False, model=None):
    url = share_url(raw)
    if not platform(url):
        return {"origin": url, "text": reader.read_url(url)}
    address = reader.redirect_x(url) if platform(url) == "x" and post_id(url) is None else url
    scope = {"reason": "browser_required"}
    if address != url:
        scope["resolved_url"] = address
    try:
        data = static_capture(address, allow_vision=allow_vision, model=model)
        return validate(address, data, "static") | {"origin": url}
    except PartialRead as exc:
        scope = exc.scope
    except ValueError:
        pass
    if browser == "codex":
        raise Incomplete(
            "静态内容不完整。请由 Codex 使用已授权浏览器核对原帖、全部配图和串帖。", url, scope
        )
    from .browser import capture

    try:
        options = {"allow_vision": True, "model": model} if allow_vision else {}
        return validate(address, capture(address, **options), "browser") | {"origin": url}
    except ValueError as exc:
        if isinstance(exc, PartialRead):
            scope = exc.scope
        elif "要求登录" in str(exc):
            scope["reason"] = "login"
        elif "缺少原作者" in str(exc):
            scope["reason"] = "comments"
        raise Incomplete(f"{exc} 未入库。可由 Codex 通过已授权浏览器补读。", url, scope) from None

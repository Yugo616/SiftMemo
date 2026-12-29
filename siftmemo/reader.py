"""Read public static web pages as untrusted text, without cookies or scripts."""

import http.client
import ipaddress
import re
import socket
from contextlib import closing
from functools import partial
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 4
TIMEOUT = 10
_PROXY_IPS = ipaddress.ip_network("198.18.0.0/15")
_MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"

_SKIP = set("head title script style noscript template svg nav aside footer form".split())
_HEADINGS = set("h1 h2 h3 h4 h5 h6".split())
_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_BLOCK = set("article main p div li br hr tr td section blockquote pre".split()) | _HEADINGS
_GATE = re.compile(
    r"(?:登[录錄]|注册|打[开開].{0,10}app).{0,12}(?:查看|访问|閱讀|阅读|解锁|[继繼][续續])"
    r"|(?:sign in|sign up|log in|register|subscribe|enable javascript) to (?:continue|read|view|access)"
    r"|^(?:请先)?(?:登[录錄]|sign in|log in|请开启javascript|please enable javascript)[.!。！]?$",
    re.I | re.M,
)


class _Body(HTMLParser):
    """Prefer article text to main content, then fall back to the whole page."""

    def __init__(self):
        super().__init__()
        self.parts = {"body": []}
        self.target = "body"
        self.heading = False
        self.with_body = set()
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK:
            self.handle_data("\n")
        if tag in _VOID:
            return
        self.stack.append((tag, self.target, self.heading))
        self.heading = self.heading or tag in _HEADINGS
        attr = dict(attrs)
        if (
            tag in _SKIP
            or "hidden" in attr
            or attr.get("aria-hidden") == "true"
            or re.search(
                r"display\s*:\s*none|visibility\s*:\s*hidden", attr.get("style") or "", re.I
            )
        ):
            self.target = None
        elif self.target is not None and tag in ("article", "main"):
            self.target = tag
            self.parts.setdefault(tag, [])

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if self.stack and self.stack[-1][0] == tag:
            _, self.target, self.heading = self.stack.pop()
        if tag in _BLOCK:
            self.handle_data("\n")

    def handle_data(self, data):
        if self.target is not None:
            self.parts[self.target].append(data)
            if not self.heading and data.strip():
                self.with_body.add(self.target)

    def extract(self, html):
        self.feed(html)
        self.close()
        target = next(k for k in ("article", "main", "body") if k in self.parts)
        if target not in self.with_body:
            return ""
        lines = (" ".join(s.split()) for s in "".join(self.parts[target]).splitlines())
        return "\n".join(line for line in lines if line)


def _public_socket(address, timeout, source_address, *, site_tls=False):
    # Connect only to the numeric address we checked. A second hostname lookup
    # could return a different address, even during the same request.
    addresses = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(item[4][0]) for item in addresses]

    # A local DNS proxy may synthesize benchmark addresses. This exception is only
    # for fixed first-party HTTPS origins with TLS name verification on port 443.
    def allowed(ip):
        return (ip.is_global and not ip.is_multicast and not ip.is_reserved) or (
            site_tls and address[1] == 443 and ip in _PROXY_IPS
        )

    if not ips or not all(map(allowed, ips)):
        raise ValueError("链接未指向公共网络")
    for ip in ips:
        try:
            return socket.create_connection((str(ip), address[1]), timeout, source_address)
        except OSError as exc:
            last_error = exc
    raise last_error


def _payload(response, limit):
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("无法读取压缩正文")
    length = response.length
    if length is not None and length > limit:
        raise ValueError("文件过大")
    data = response.read(limit + 1)
    if not data or len(data) > limit or (length is not None and len(data) != length):
        raise ValueError("传输不完整或超出大小限制")
    return data


def _text(response, raw):
    mime = response.headers.get_content_type()
    if not response.getheader("Content-Type") or mime not in (
        "text/html",
        "text/plain",
        "application/xhtml+xml",
    ):
        raise ValueError("仅支持静态网页或纯文本")
    data = _payload(response, MAX_BYTES)
    charset = response.headers.get_content_charset()
    if not charset and mime != "text/plain":
        meta = re.search(rb"""<meta\s+[^>]*?charset\s*=\s*['"]?([\w.-]+)""", data[:1024], re.I)
        if meta:
            charset = meta[1].decode("ascii")
    text = data.decode(charset or "utf-8-sig").strip()
    if raw:
        if not text or "\x00" in text:
            raise ValueError("未取得有效页面")
        return text
    if mime != "text/plain":
        text = _Body().extract(text)
    if not text or "\x00" in text or _GATE.search(text):
        raise ValueError("未取得可用正文，可能需要登录或动态加载")
    return text


def _fetch(url, raw):
    from .share import platform, post_id

    site, key = platform(url), post_id(url)
    if raw and not site:
        raise ValueError("仅接受已支持平台的分享链接")
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if platform(url) != site or (key and post_id(url) != key):
                raise ValueError("跳转目标不属于同一平台的原帖")
            key = key or post_id(url)
            parts = urlsplit(url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username is not None
                or "%" in parts.hostname
            ):
                raise ValueError("需要无登录凭据的公开 HTTP(S) 链接")
            transport = (
                http.client.HTTPSConnection
                if parts.scheme == "https"
                else http.client.HTTPConnection
            )
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            port = transport.default_port if parts.port is None else parts.port
            with closing(transport(parts.hostname, port, timeout=TIMEOUT)) as conn:
                # http.client keeps the hostname for TLS validation and the Host header.
                conn._create_connection = partial(
                    _public_socket, site_tls=bool(site and parts.scheme == "https")
                )
                headers = {"User-Agent": _MOBILE} if site == "xhs" else {}
                conn.request("GET", quote(path, safe="/%?&=;:+,@!$'()*~-"), headers=headers)
                with conn.getresponse() as response:
                    location = response.getheader("Location")
                    if response.status in (301, 302, 303, 307, 308) and location:
                        url = urljoin(url, location)
                        if parts.scheme == "https" and urlsplit(url).scheme != "https":
                            raise ValueError("跳转目标不再使用 HTTPS")
                        continue
                    if response.status != 200:
                        raise ValueError(f"未取得完整正文（HTTP {response.status}）")
                    return url, _text(response, raw)
        raise ValueError("链接重定向次数过多")
    except (OSError, http.client.HTTPException, UnicodeError, LookupError, AssertionError) as exc:
        raise ValueError("网络连接或正文解码失败，请粘贴原帖全文。") from exc
    except ValueError as exc:
        raise ValueError(f"{exc}，请粘贴原帖全文。") from exc


def _retry_transient(get, url):
    # A single retry only for interrupted unauthenticated GETs. No retry on HTTP
    # status, challenge, TLS certificate, parser or domain validation failures.
    try:
        return get(url)
    except ValueError as exc:
        if not isinstance(
            exc.__cause__, (TimeoutError, ConnectionResetError, http.client.RemoteDisconnected)
        ):
            raise
    return get(url)


def read_public(url: str) -> tuple[str, str]:
    """Read a supported public share and return its final URL and raw page."""
    return _retry_transient(partial(_fetch, raw=True), url)


def redirect_x(url):
    """Inspect a t.co response header. Never navigate an unverified destination."""
    from .share import platform, post_id

    p = urlsplit(url)
    if p.hostname != "t.co" or platform(url) != "x":
        raise ValueError("需要具体的 X 短链接")
    try:
        with closing(http.client.HTTPSConnection("t.co", timeout=TIMEOUT)) as conn:
            conn._create_connection = partial(_public_socket, site_tls=True)
            conn.request("GET", p.path)
            with conn.getresponse() as response:
                dest = response.getheader("Location")
                if (
                    response.status in (301, 302, 303, 307, 308)
                    and platform(dest) == "x"
                    and post_id(dest)
                    and urlsplit(dest).scheme == "https"
                ):
                    return dest
    except (OSError, http.client.HTTPException):
        pass
    raise ValueError("短链接未确认指向 X 原帖，请提供帖子直链。")


def read_image(url: str) -> bytes:
    return _retry_transient(_read_image, url)


def _read_image(url: str) -> bytes:
    """Read an image declared by a public note. No profile, cookies or redirects."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.netloc.lower() != parts.hostname
        or not re.fullmatch(r"[a-z0-9-]+\.(?:xhscdn|rednotecdn)\.com", parts.hostname)
        or not parts.path
        or re.search(r"[\s\\]", url)
    ):
        raise ValueError("配图不在受支持的 HTTPS 图片域")
    try:
        with closing(http.client.HTTPSConnection(parts.hostname, timeout=TIMEOUT)) as conn:
            conn._create_connection = partial(_public_socket, site_tls=True)
            path = parts.path + ("?" + parts.query if parts.query else "")
            conn.request(
                "GET", quote(path, safe="/%?&=;:+,@!$'()*~-"), headers={"User-Agent": _MOBILE}
            )
            with conn.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() not in (
                    "image/jpeg",
                    "image/png",
                    "image/webp",
                ):
                    raise ValueError("取不到原图")
                return _payload(response, 24 * 1024 * 1024)
    except (OSError, http.client.HTTPException, UnicodeError) as exc:
        raise ValueError("读取配图失败") from exc


def read_url(url: str) -> str:
    """Read generic pages as visible text. Social posts require stronger checks."""
    from .share import platform, static_capture

    if platform(url):
        from .capture import validate

        return validate(url, static_capture(url), "static")["text"]
    return _fetch(url, raw=False)[1]

"""Read public static web pages as untrusted text, without cookies or scripts."""

import http.client
import ipaddress
import re
import socket
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 4
TIMEOUT = 10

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


def _public_socket(address, timeout, source_address):
    # Connect only to the numeric address we checked. A second hostname lookup
    # could return a different address, even during the same request.
    addresses = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(item[4][0]) for item in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise ValueError("链接未指向公共网络")
    for ip in ips:
        try:
            return socket.create_connection((str(ip), address[1]), timeout, source_address)
        except OSError as exc:
            last_error = exc
    raise last_error


def _text(response):
    mime = response.headers.get_content_type()
    if not response.getheader("Content-Type") or mime not in (
        "text/html",
        "text/plain",
        "application/xhtml+xml",
    ):
        raise ValueError("仅支持静态网页或纯文本")
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("无法读取压缩正文")
    length = response.length
    if length is not None and length > MAX_BYTES:
        raise ValueError("网页过大")
    data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("网页过大")
    if length is not None and len(data) != length:
        raise ValueError("正文传输不完整")
    charset = response.headers.get_content_charset()
    if not charset and mime != "text/plain":
        meta = re.search(rb"""<meta\s+[^>]*?charset\s*=\s*['"]?([\w.-]+)""", data[:1024], re.I)
        if meta:
            charset = meta[1].decode("ascii")
    text = data.decode(charset or "utf-8-sig").strip()
    if mime != "text/plain":
        text = _Body().extract(text)
    if not text or "\x00" in text or _GATE.search(text):
        raise ValueError("未取得可用正文，可能需要登录或动态加载")
    return text


def read_url(url: str) -> str:
    """Return visible text or explain how to supply a missing original."""
    try:
        for _ in range(MAX_REDIRECTS + 1):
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
                conn._create_connection = _public_socket
                conn.request("GET", quote(path, safe="/%?&=;:+,@!$'()*~-"))
                with conn.getresponse() as response:
                    location = response.getheader("Location")
                    if response.status in (301, 302, 303, 307, 308) and location:
                        url = urljoin(url, location)
                        if parts.scheme == "https" and urlsplit(url).scheme != "https":
                            raise ValueError("跳转目标不再使用 HTTPS")
                        continue
                    if response.status != 200:
                        raise ValueError(f"未取得完整正文（HTTP {response.status}）")
                    return _text(response)
        raise ValueError("链接重定向次数过多")
    except (OSError, http.client.HTTPException, UnicodeError, LookupError, AssertionError) as exc:
        raise ValueError("网络连接或正文解码失败，请粘贴原帖全文。") from exc
    except ValueError as exc:
        raise ValueError(f"{exc}，请粘贴原帖全文。") from exc

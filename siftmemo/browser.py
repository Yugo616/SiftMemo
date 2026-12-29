"""Optional agent-browser adapter. Reuse only an explicitly named, running session."""

import json
import os
import re
import subprocess
import tempfile
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from .share import PartialRead, platform, post_id

_TIMEOUT = 35
_ENV = (
    "HOME",
    "PATH",
    "TMPDIR",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "SYSTEMROOT",
    "LANG",
    "DISPLAY",
    "XDG_RUNTIME_DIR",
)
_DOMAINS = {
    "x": "x.com,*.x.com,twitter.com,*.twitter.com,*.twimg.com",
    "xhs": "xiaohongshu.com,*.xiaohongshu.com,xhslink.com,*.xhslink.com,*.xhscdn.com,rednote.com,*.rednote.com,*.rednotecdn.com",
}


class Tab:
    """A temporary tab in an authorized automation session or fresh public browser."""

    def __init__(self, site, *, allow_vision=False, model=None):
        self.allow_vision = allow_vision
        self.model = model
        self.vision_usage = []
        self.site = site
        session = os.getenv("SIFTMEMO_BROWSER_SESSION")
        self.shared = bool(session)
        self.session = session or "siftmemo-" + uuid4().hex
        self.id = None
        self.current = None

    def _run(self, *args, stdin=None):
        command = [
            "agent-browser",
            "--session",
            self.session,
            "--config",
            str(self.folder / "config.json"),
        ]
        if not self.shared:
            command.extend(["--allowed-domains", _DOMAINS[self.site]])
        try:
            result = subprocess.run(
                [*command, "--json", *args],
                input=stdin or "",
                text=True,
                encoding="utf-8",
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=self.folder,
                timeout=_TIMEOUT,
                env={k: os.environ[k] for k in _ENV if k in os.environ},
            )
            if result.returncode:
                raise ValueError
            data = json.loads(result.stdout)
            if args[0] == "batch":
                (data,) = data
                field = "result"
            else:
                field = "data"
            if not data["success"] or not isinstance(data[field], dict):
                raise ValueError
            return data[field]
        except (
            ValueError,
            OSError,
            subprocess.SubprocessError,
            KeyError,
            TypeError,
            RecursionError,
        ):
            raise ValueError("浏览器操作失败，请检查 agent-browser、页面访问或网络。") from None

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        try:
            (self.folder / "config.json").write_text("{}", encoding="utf-8")
            if self.shared:
                if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", self.session):
                    raise ValueError("无效的浏览器会话名")
                if self.session not in self._run("session", "list").get("sessions", []):
                    raise ValueError("指定的浏览器会话未运行，请先打开已授权的专用会话。")
            self.id = self._run("tab", "new").get("tabId")
            if not isinstance(self.id, str) or not re.fullmatch("t[0-9]+", self.id):
                self.id = None
                raise ValueError("浏览器需要支持稳定的标签页编号")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        with suppress(ValueError):
            if self.shared:
                if self.id:
                    self._run("tab", "close", self.id)
            else:
                self._run("close")
        self.temp.cleanup()

    def _check(self):
        pages = self._run("tab", "list").get("tabs", [])
        active = next((p for p in pages if p.get("active")), None)
        if not active or active.get("tabId") != self.id:
            raise ValueError("浏览器已切换标签页，停止读取。")
        current = active.get("url")
        if self.current and (
            platform(current) != self.site
            or urlsplit(current).scheme != "https"
            or post_id(current) != self.current
        ):
            raise ValueError("已离开原帖，停止读取。")

    def open(self, url):
        if platform(url) != self.site or (self.site == "x" and not post_id(url)):
            raise ValueError("只能打开同一平台的帖子。")
        self._check()
        url = urlsplit(url)._replace(scheme="https").geturl()
        # Browser echoes batch arguments. Never display its raw output, URLs or errors.
        self._run("batch", "--bail", stdin=json.dumps([["open", url]]))
        resolved = self._run("get", "url").get("url")
        if (
            platform(resolved) != self.site
            or urlsplit(resolved).scheme != "https"
            or not post_id(resolved)
            or post_id(url) not in (None, post_id(resolved))
        ):
            raise ValueError("未打开原帖，可能需要登录、验证或新的分享链接。")
        self.current = post_id(resolved)
        self._check()
        return resolved

    def wait(self, expression):
        self._check()
        self._run("wait", "--fn", expression)
        self._check()

    def eval(self, expression):
        self._check()
        value = self._run("eval", "--stdin", stdin=expression).get("result")
        self._check()
        return value

    def click(self, selector):
        self._check()
        self._run("click", selector)
        self._check()

    def png(self, selector):
        self._check()
        target = self.folder / "image.png"
        try:
            self._run("screenshot", selector, str(target))
            self._check()
            return target.read_bytes()
        except OSError:
            raise ValueError("未能读取配图。") from None
        finally:
            target.unlink(missing_ok=True)


def capture(url, *, allow_vision=False, model=None):
    site = platform(url)
    if not site:
        raise ValueError("浏览器只用于受支持的分享链接")
    from . import gallery, thread

    with Tab(site, allow_vision=allow_vision, model=model) as tab:
        resolved = tab.open(url)
        adapter = gallery if site == "xhs" else thread
        tab.coverage = {"reason": "browser_required"}
        try:
            data = adapter.capture(tab, resolved)
        except ValueError as exc:
            if "要求登录" in str(exc) or "无法访问，请检查登录" in str(exc):
                tab.coverage["reason"] = "login"
            raise PartialRead(resolved_url=resolved, detail=str(exc), **tab.coverage) from None
        return dict(data, shared=tab.shared, vision_usage=tab.vision_usage)

"""Capture only a visible Xiaohongshu note and its ordered gallery."""

import re

from . import vision
from .reader import _GATE
from .share import platform, post_id

_ACTIVE = "#noteContainer .note-slider .swiper-slide-active img"
_SINGLE = "#noteContainer .note-slider-img img"
_NEXT = "#noteContainer .arrow-controller.right"
_MAX_PAGES = 100
_CUT = re.compile(r"(?:展开(?:全文|更多)?|查看全文|阅读全文|显示更多|未完待续|…|\.{3})\s*$", re.M)

# Inspect rendered elements only. The same snapshot guards the screenshot on both sides.
_STATE = r"""(() => {
    const root = document.querySelector("#noteContainer");
    const visible = e => e && e.getClientRects().length > 0 &&
        getComputedStyle(e).visibility === "visible" && getComputedStyle(e).opacity !== "0";
    if ([...document.querySelectorAll(".login-modal, .login-mask, .verify-modal, .captcha-modal, [role=dialog]")]
        .some(e => visible(e) && /登录|验证码|安全验证|打开APP查看/i.test(e.innerText)))
        return {gate:true};
    if (!visible(root)) return null;
    const find = s => root.querySelector(s);
    const d = find("#detail-desc");
    const clipped = !!(d && (!visible(d) || (d.clientHeight > 0 && d.scrollHeight > d.clientHeight+1 &&
        /hidden|clip/.test(getComputedStyle(d).overflowY)) ||
        [...d.querySelectorAll("a,button,[role=button]")].some(e => visible(e) && /^(展开|显示更多|全文)/.test(e.innerText))));
    const slides = [...root.querySelectorAll(".note-slider .swiper-slide:not(.swiper-slide-duplicate)")];
    const active = find(".note-slider .swiper-slide-active");
    const counter = find(".slider-zoom-in");
    const photos = document.querySelectorAll(slides.length ? "ACTIVE_SELECTOR" : "SINGLE_SELECTOR");
    const img = photos[0];
    const moving = active?.parentElement?.getAnimations().some(a => a.playState === "running");
    const next = root.querySelectorAll(".arrow-controller.right");
    return {
        key: location.pathname.split("/").filter(Boolean).pop(),
        title: find("#detail-title")?.innerText.trim() || "",
        body: d?.innerText.trim() || "", clipped,
        gallery: !!(counter || find(".note-slider,.note-slider-img,.swiper-slide") || next.length),
        video: !!find("video,.note-video"),
        counter: counter?.innerText.trim() || "",
        indexes: slides.map(e => e.getAttribute("data-swiper-slide-index")),
        active: active?.getAttribute("data-swiper-slide-index") ?? null,
        ready: photos.length === 1 && !moving && visible(img) && img.complete &&
            img.naturalWidth > 0 && img.naturalHeight > 0,
        next: next.length === 1 && !next[0].matches("[disabled],[aria-disabled=true]")
    };
})()""".replace("ACTIVE_SELECTOR", _ACTIVE).replace("SINGLE_SELECTOR", _SINGLE)


# Sample only visible, note-scoped badges and comments, after the last stable image.
_CLUES = r"""(() => {
    const root = document.querySelector("#noteContainer");
    if (!root) return {};
    const shown = e => e && e.getClientRects().length && getComputedStyle(e).visibility==="visible";
    const comments = [...root.querySelectorAll(".comment-item,.reply-item")].filter(shown)
        .slice(0,24).map(item => {
            const local = sel => [...item.querySelectorAll(sel)].find(e => shown(e) &&
                e.closest(".comment-item,.reply-item") === item);
            const body = local(".content .note-text,.comment-content,.comment-text-box,.reply-content");
            const badge = local(".author-tag,.author-label");
            return {role:badge?.innerText.trim()==="作者" ? "author" : "unknown",
                    text:body?.innerText.trim() || ""};
        }).filter(c => c.text && c.text.length<=240);
    const labels = [...root.querySelectorAll(".note-content .note-declaration,.note-content .disclaimer")]
        .filter(shown).slice(0,8).map(e => e.innerText.trim());
    return {comments,author:{labels}};
})()"""


def _frame(tab, page):
    # Only a local loop index enters the predicate. No content is evaluated as code.
    condition = (
        "s => !!s && (s.gate || s.video || s.clipped || "
        f"(s.ready && Number(s.active) === {page - 1}))"
    )
    try:
        tab.wait(f"({condition})({_STATE})")
        state = tab.eval(_STATE)
    except ValueError:
        raise ValueError(f"小红书第 {page} 页未能加载，请检查页面和登录状态。") from None
    if not state or state.get("gate"):
        raise ValueError(f"小红书第 {page} 页无法访问，请检查登录或验证。")
    return state


def _count(state, page):
    if not state["gallery"]:
        return 0
    indexes = state["indexes"]
    total = len(indexes) or 1
    badge = re.sub(r"\s", "", state["counter"])
    if (
        not state["ready"]
        or total > _MAX_PAGES
        or (total == 1 and not badge and state["next"])
        or ((total > 1 or badge) and badge != f"{page}/{total}")
        or (total > 1 and indexes != [str(i) for i in range(total)])
        or (state["active"] != str(page - 1) and not (total == 1 and state["active"] is None))
    ):
        raise ValueError(f"小红书第 {page} 页图片未加载或页码不完整。")
    return total


def capture(tab, resolved_url: str) -> dict:
    key = post_id(resolved_url)
    if platform(resolved_url) != "xhs" or not key:
        raise ValueError("未打开具体的小红书笔记。")
    images = []
    tab.coverage = {"reason": "truncated", "expected_posts": 1}
    state = _frame(tab, 1)
    total = _count(state, 1)
    body = state["body"]
    if (
        state["key"] != key
        or state["clipped"]
        or state["video"]
        or (not body and total < 2)
        or not total
        or (body and body == state["title"])
        or _GATE.search(body)
        or _CUT.search(body)
    ):
        raise ValueError("小红书第 1 页无法确认正文完整，或有未读取的视频。")
    tab.coverage.update(reason="images", expected_images=total, images=0)
    previous = None
    for page in range(1, total + 1):
        if page > 1:
            try:
                if not state["next"]:
                    raise ValueError
                tab.click(_NEXT)
            except ValueError:
                raise ValueError(f"无法打开小红书第 {page} 页。") from None
            state = _frame(tab, page)
        if (
            state["key"] != key
            or state["body"] != body
            or state["video"]
            or state["clipped"]
            or _count(state, page) != total
        ):
            raise ValueError(f"小红书第 {page} 页与原笔记不符。")
        try:
            png = tab.png(_ACTIVE if state["indexes"] else _SINGLE)
            if previous == png or tab.eval(_STATE) != state:
                raise ValueError
            previous = png
            image = vision.screenshot(tab, png, page, resolved_url)
        except ValueError:
            raise ValueError(f"小红书第 {page} 页配图文字未能核实，请逐图查看。") from None
        images.append(image)
        tab.coverage["images"] = len(images)
    post = dict(url=resolved_url, body=body, images=images, image_count=total, complete=True)
    clues = tab.eval(_CLUES) or {}
    return dict(
        resolved_url=resolved_url,
        posts=[post],
        thread_complete=True,
        comments=clues.get("comments", []),
        author=clues.get("author", {}),
    )

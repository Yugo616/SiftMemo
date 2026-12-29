"""Read X status permalinks using only visible articles and neighbouring posts."""

import re
from urllib.parse import urlsplit

from . import vision
from .reader import _GATE
from .share import platform, post_id

_MAX_POSTS = 32
_CUT = re.compile(r"(?:…|\.{3}|展开(?:全文)?|显示更多|show more|read more|未完待续)\s*$", re.I)
_MORE = "button[data-siftmemo-more]"
_PREFIX = re.compile(r"^[\s🧵(（\[]*(\d+)/(?:([0-9]+)|[nN])?(?![a-zA-Z0-9/])")
_SUFFIX = re.compile(r"(?:[\s(（\[])(\d+)/([0-9]+)[)）\]]?\s*$")

# Re-open each direct neighbour as the focal article. Each permalink gives us a
# fresh window even when X has removed older cards from its virtualized list.
_STATE = r"""(() => {
  const visible = node => node && node.getClientRects().length &&
      getComputedStyle(node).visibility === "visible";
  if ([...document.querySelectorAll('[role=dialog]')].some(d => visible(d) &&
      /log in|sign in|登录|登入|驗證|验证/i.test(d.innerText))) return {blocked:true};
  const root = document.querySelector('[data-testid=primaryColumn]');
  const id = location.pathname.match(/\/status\/(\d+)/)?.[1];
  if (!root || !id) return null;
  const cells = [...root.querySelectorAll('[data-testid=cellInnerDiv]')].filter(visible);
  const article = c => c.querySelector('article[data-testid=tweet]');
  const own = (a, selector) => [...a.querySelectorAll(selector)].filter(e => {
    const wrapper = e.closest('div[role=link]');
    return e.closest('article') === a && !(wrapper && a.contains(wrapper) &&
      wrapper.querySelector('[data-testid=User-Name]'));
  });
  const url = a => {
    if (!a) return null;
    const links = own(a, 'time').map(t => t.closest('a')).filter(l => l &&
       l.origin === location.origin && /^\/[a-z0-9_]+\/status\/\d+$/i.test(l.pathname));
    return links.length === 1 ? location.origin + links[0].pathname : null;
  };
  const index = cells.findIndex(c => url(article(c))?.endsWith('/status/' + id));
  if (index < 0) return null;
  const a = article(cells[index]);
  const texts = own(a, '[data-testid=tweetText]');
  const buttons = own(a, '[data-testid=tweet-text-show-more-link]').filter(visible);
  const state = {url:url(a), photos:[], body:"", gap:false, more:buttons.length > 0,
    unsupported:texts.length > 1 || buttons.length > 1 || buttons.some(b => !b.matches('button')) ||
      !!own(a, 'video,[data-testid=videoPlayer],[data-testid=twitterArticleRichTextView]').length};
  function adjacent(direction) {
    for (let i = index + direction; i >= 0 && i < cells.length; i += direction) {
      const c = cells[i];
      if (c.querySelector('[data-testid=placementTracking]') ||
          /^(Discover more|More posts|You might like|相关推荐|发现更多|探索更多)/i.test(c.innerText)) break;
      if (article(c)) {
        const link = url(article(c));
        if (!link) state.gap = true;
        return link;
      }
      if (/show (more|this thread)|unavailable|deleted|hidden replies|sign in to|log in to|查看更多|显示更多|查看此主题|已删除|不可用|登录后/i.test(c.innerText)) {
        state.gap = true;
        break;
      }
      if (c.querySelector('[role=progressbar]')) state.loading = true;
    }
    return null;
  }
  state.prev = adjacent(-1);
  state.following = adjacent(1);
  const replies = own(a,'[data-testid=reply]').filter(visible)[0];
  if (!state.following && replies &&
      /[1-9]/.test(replies.innerText || replies.getAttribute('aria-label') || '')) state.loading=true;
  if ([...root.querySelectorAll('a[href*="/i/flow/login"],a[href="/login"]')]
      .some(el => visible(el) && !el.closest('article') && /log in|sign in|登录|登入/i.test(el.innerText)))
      state.blocked=true;
  state.labels = own(a,'[data-testid=User-Name] [aria-label]').filter(visible)
      .map(e=>e.getAttribute('aria-label')).filter(s=>/^(automated|自动化账号)/i.test(s));
  document.querySelectorAll('[data-siftmemo-more]').forEach(n => n.removeAttribute('data-siftmemo-more'));
  document.querySelectorAll('[data-siftmemo-photo]').forEach(n => n.removeAttribute('data-siftmemo-photo'));
  if (state.more) buttons[0].setAttribute('data-siftmemo-more','');
  if (texts.length) {
    const text = texts[0], clone = text.cloneNode(true);
    const original = [...text.querySelectorAll('*')];
    clone.querySelectorAll('*').forEach((copy, i) => {
      const el = original[i];
      if (el.hidden || el.getAttribute('aria-hidden') === 'true' ||
          getComputedStyle(el).display === 'none' || getComputedStyle(el).visibility === 'hidden')
        copy.remove();
    });
    if (!visible(text) || (text.scrollHeight > text.clientHeight+1 &&
        /hidden|clip/.test(getComputedStyle(text).overflowY))) state.clipped = true;
    clone.querySelectorAll('img').forEach(i => i.replaceWith(i.alt));
    clone.querySelectorAll('br').forEach(b => b.replaceWith('\n'));
    clone.querySelectorAll('a').forEach(l => {
      if (l.hostname === 't.co' && l.protocol === 'https:' && /…$/.test(l.textContent.trim()))
        l.textContent = l.href;
    });
    state.body = clone.textContent.trim();
  }
  const media = [];
  for (const holder of own(a, '[data-testid=tweetPhoto]')) {
    const image = holder.querySelector('img'), link = holder.closest('a');
    const path = link?.pathname.split('/photo/');
    if (!image || !link || link.origin+path[0] !== state.url || !/^[1-9]\d*$/.test(path[1]))
      { state.unsupported = true; continue; }
    if (!visible(image) || !image.complete || !image.naturalWidth || !image.clientWidth)
      state.loading = true;
    media.push(new URL(image.currentSrc || image.src, location.href).pathname);
    if (Math.abs(image.naturalHeight*image.clientWidth/image.naturalWidth-image.clientHeight) > 2)
      state.full = media;
    image.setAttribute('data-siftmemo-photo',path[1]);
    state.photos.push(Number(path[1]));
  }
  return state;
})()"""

# A gallery tile can be centre-cropped. Only trust an uncropped image in the
# platform viewer if its permalink AND media identity match the observed tile.
_PHOTO = r"""(() => {
  const pictures = [...document.querySelectorAll('[role=dialog] img')].filter(img => {
    const rect = img.getBoundingClientRect();
    return !img.closest('article') && img.complete && img.naturalWidth && rect.width &&
      rect.top >= -1 && rect.left >= -1 && rect.right <= innerWidth+1 &&
      rect.bottom <= innerHeight+1 && getComputedStyle(img).visibility === 'visible' &&
      /^https:\/\/pbs\.twimg\.com\/media\//.test(img.currentSrc) &&
      (getComputedStyle(img).objectFit === 'contain' ||
       Math.abs(img.naturalHeight*rect.width/img.naturalWidth-rect.height) <= 2);
  });
  if (pictures.length !== 1) return null;
  document.querySelectorAll('[data-siftmemo-full]').forEach(e => e.removeAttribute('data-siftmemo-full'));
  pictures[0].setAttribute('data-siftmemo-full', '');
  return {url:location.origin + location.pathname, path:new URL(pictures[0].currentSrc).pathname};
})()"""


def _frame(tab, expected, expanded=False):
    ready = (
        "s => s && (s.blocked || (!s.loading && !s.more))"
        if expanded
        else "s => s && (s.blocked || !s.loading)"
    )
    try:
        tab.wait(f"({ready})({_STATE})")
        row = tab.eval(_STATE)
    except ValueError:
        raise ValueError("X 正文或串帖未加载，请检查页面及登录状态。") from None
    if not row or row.get("blocked"):
        raise ValueError("X 要求登录或验证。")
    if platform(row.get("url")) != "x" or post_id(row["url"]) != expected:
        raise ValueError("X 正文与请求的帖子不符。")
    return row


def _image(tab, row, page):
    if not row.get("full"):
        png = tab.png(f'img[data-siftmemo-photo="{page}"]')
        if tab.eval(_STATE) != row:
            raise ValueError
        return png
    url = f"{row['url']}/photo/{page}"
    if tab.open(url) != url:
        raise ValueError
    tab.wait(f"!!{_PHOTO}")
    view = tab.eval(_PHOTO)
    if not view or view["url"] != url or view["path"] != row["full"][page - 1]:
        raise ValueError
    png = tab.png("img[data-siftmemo-full]")
    if tab.eval(_PHOTO) != view:
        raise ValueError
    return png


def _read(tab, key):
    row = _frame(tab, key)
    if row.get("more"):
        before = row["body"].strip()
        try:
            tab.click(_MORE)
        except ValueError:
            raise ValueError("无法展开这条 X 帖子。") from None
        row = _frame(tab, key, expanded=True)
        if row["body"].strip() == before:
            raise ValueError("未能确认 X 正文已经展开。")
    if row.get("unsupported") or row.get("clipped"):
        raise ValueError("X 正文或配图被裁剪，或含未读取的媒体，请核对原帖。")
    if row.get("loading") or row.get("more") or row.get("gap"):
        raise ValueError("X 正文或串帖有折叠、缺页或尚未加载。")
    body = row["body"].strip()
    if (not body and not row["photos"]) or _GATE.search(body) or _CUT.search(body):
        raise ValueError("X 正文为空、被截断或需要登录。")
    images = []
    if (
        row["photos"] != list(range(1, len(row["photos"]) + 1))
        or row.get("full")
        and len(row["full"]) != len(row["photos"])
    ):
        raise ValueError("X 配图顺序或页数不完整。")
    tab.coverage["reason"] = "images"
    for page in row["photos"]:
        try:
            image = vision.screenshot(tab, _image(tab, row, page), page, row["url"])
        except ValueError:
            raise ValueError(f"X 第 {page} 张配图文字需逐图核对。") from None
        images.append(image)
        tab.coverage["images"] += 1
    tab.coverage["posts"] += 1
    tab.coverage["reason"] = "thread"
    post = dict(url=row["url"], body=body, images=images, image_count=len(images), complete=True)
    return row, post


def _author(url):
    if platform(url) != "x" or not re.fullmatch(
        r"/[A-Za-z0-9_]+/status/[0-9]+", urlsplit(url).path
    ):
        raise ValueError("无法确认 X 串帖链接。")
    return urlsplit(url).path.split("/")[1].lower()


def check_sequence(posts):
    numbers = [_PREFIX.match(p["body"]) or _SUFFIX.search(p["body"]) for p in posts]
    indexed = [m for m in numbers if m]
    expected = {int(m[2]) for m in indexed if m[2]}
    if indexed and (
        [int(m[1]) for m in indexed] != list(range(1, len(indexed) + 1))
        or (expected and expected != {len(indexed)})
        or (not expected and len(indexed) == 1)
    ):
        raise ValueError("X 串帖序号不连续或总数不符。")
    if len(posts) == 1 and re.search(r"🧵|\bthread\b|串帖", posts[0]["body"], re.I):
        raise ValueError("未能找到 X 串帖后续内容。")


def capture(tab, resolved_url: str) -> dict:
    key = post_id(resolved_url)
    if platform(resolved_url) != "x" or not key:
        raise ValueError("需要具体的 X 帖子。")
    parsed = urlsplit(resolved_url)
    if "/photo/" in parsed.path or "/video/" in parsed.path:
        status = re.sub(r"/(?:photo|video)/\d+/?$", "", parsed.path)
        opened = tab.open(parsed._replace(path=status, query="", fragment="").geturl())
        if platform(opened) != "x" or post_id(opened) != key:
            raise ValueError("未能从 X 配图返回对应原帖。")
    tab.coverage = {"reason": "thread", "posts": 0, "images": 0}
    focus, first = _read(tab, key)
    author = _author(first["url"])
    by_direction = []
    seen = {key}
    for direction, reverse in (("prev", "following"), ("following", "prev")):
        row = focus
        branch = []
        while link := row.get(direction):
            if _author(link) != author:
                break
            uid = post_id(link)
            if uid in seen or len(seen) >= _MAX_POSTS:
                raise ValueError("X 串帖重复或过长，无法确认完整性。")
            seen.add(uid)
            previous = post_id(row["url"])
            opened = tab.open(link)
            if platform(opened) != "x" or post_id(opened) != uid:
                raise ValueError("X 串帖链接与预期不符。")
            row, post = _read(tab, uid)
            back = row.get(reverse)
            if (
                _author(post["url"]) != author
                or _author(back) != author
                or post_id(back) != previous
            ):
                raise ValueError("无法确认同作者 X 串帖的上下篇关系。")
            branch.append(post)
        by_direction.append(branch)
    posts = [*reversed(by_direction[0]), first, *by_direction[1]]
    check_sequence(posts)
    previous = None
    for post in posts:
        post["reply_to"] = previous
        previous = post_id(post["url"])
    return dict(
        resolved_url=resolved_url,
        posts=posts,
        thread_complete=True,
        author={"labels": focus.get("labels", [])},
    )

"""
Service extractor — pull SERVICE NAMES *and* short descriptions from a homepage.

Most pages already list what a business does. The website builder wants more than
bare titles: it wants a 1-2 sentence blurb per service so the demo can ship a real
"Services" section instead of a placeholder. This extractor mines three common
shapes from the already-fetched homepage HTML (no network, stdlib regex only):

  1. Service CARDS — a heading (h2..h4 or a .service/.card title) followed by a
     short paragraph. The classic "icon + title + blurb" grid.
  2. FAQs — "What is X?" / "Do you offer Y?" questions paired with their answer
     paragraph (an FAQ is just a service description in Q&A clothing).
  3. MENU / list items — definition lists (<dt>/<dd>) and list items shaped as
     "Name — description" / "Name: description".

Output (per the Phase-B contract):
  services              -> "|"-joined service names
  service_descriptions  -> "|"-joined blurbs, PARALLEL to services (same order /
                           length; a service with no blurb gets an empty slot so
                           the two lists stay index-aligned for the builder).

Pure + offline-testable: reads ctx.html only, never fetches, never raises to the
caller (risky parsing is wrapped). Falls back to ctx.html when ctx.soup is None.
"""

from __future__ import annotations

import re

NAME = "services"

# How many services we keep — enough for a section, not a scrape dump.
_MAX_SERVICES = 12
# A blurb shorter than this is probably a stray fragment / label, not a sentence.
_MIN_DESC_LEN = 25
# Cap a blurb so one runaway paragraph can't bloat the cell.
_MAX_DESC_LEN = 320
_MIN_NAME_LEN = 3
_MAX_NAME_LEN = 60

# Headings/labels that look like a service section but are NOT a single service.
_NON_SERVICE_TITLES = {
    "services",
    "our services",
    "what we do",
    "what we offer",
    "our work",
    "menu",
    "our menu",
    "faq",
    "faqs",
    "frequently asked questions",
    "about",
    "about us",
    "contact",
    "contact us",
    "home",
    "welcome",
    "testimonials",
    "reviews",
    "our team",
    "team",
    "gallery",
    "portfolio",
    "pricing",
    "prices",
    "get a quote",
    "request a quote",
    "book now",
    "hours",
    "location",
    "directions",
    "blog",
    "news",
    "careers",
    "why choose us",
    "why us",
    "how it works",
    "get started",
    "learn more",
    "read more",
    "see more",
    "view all",
    "follow us",
    "newsletter",
    "subscribe",
    "sign up",
    "log in",
    "login",
}

# Words that, if they ARE the whole title, mean it's chrome not a service.
_TITLE_STOPWORDS = re.compile(r"^(?:read|learn|see|view|click|find|get)\b", re.IGNORECASE)

# FAQ question shapes — interrogatives + "do/can/will you …".
_FAQ_LEAD = re.compile(
    r"^\s*(?:what|how|why|when|where|which|who|do|does|can|will|are|is)\b", re.IGNORECASE
)


def _strip_tags(s: str) -> str:
    """Drop tags + collapse whitespace; decode the few entities we care about."""
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = (
        s.replace("&amp;", "&")
        .replace("&nbsp;", " ")
        .replace("&#39;", "'")
        .replace("&rsquo;", "'")
        .replace("&ldquo;", '"')
        .replace("&rdquo;", '"')
        .replace("&quot;", '"')
        .replace("&#8217;", "'")
    )
    return re.sub(r"\s+", " ", s).strip()


def _clean_name(raw: str) -> str:
    name = _strip_tags(raw).strip(" .:–—-•|")
    if not name:
        return ""
    low = name.lower().strip(" ?")
    if low in _NON_SERVICE_TITLES or _TITLE_STOPWORDS.match(name):
        return ""
    if not (_MIN_NAME_LEN <= len(name) <= _MAX_NAME_LEN):
        return ""
    # A "name" that is really a sentence (ends with a period and has many words)
    # is a description, not a title.
    if len(name.split()) > 8:
        return ""
    return name


def _clean_desc(raw: str, *, name: str = "") -> str:
    desc = _strip_tags(raw)
    if not desc:
        return ""
    # Don't echo the title back as its own description.
    if name and desc.lower().strip(" .:") == name.lower().strip(" .:"):
        return ""
    if len(desc) < _MIN_DESC_LEN:
        return ""
    if len(desc) > _MAX_DESC_LEN:
        # cut at a sentence/word boundary near the cap
        cut = desc[:_MAX_DESC_LEN]
        dot = cut.rfind(". ")
        if dot >= _MIN_DESC_LEN:
            desc = cut[: dot + 1]
        else:
            desc = cut.rsplit(" ", 1)[0] + "…"
    return desc.strip()


# ── Card shape: heading then a paragraph ───────────────────────────────────────
# Capture a heading (h2..h4) and the immediately-following <p> (skipping nested
# tags between them). Non-greedy, tolerant of attributes/whitespace.
_CARD_RE = re.compile(
    r"<h([2-4])\b[^>]*>(?P<title>.*?)</h\1>\s*"
    r"(?:<[^/p][^>]*>\s*)*"  # optional wrapper tags (not a closing/p tag)
    r"<p\b[^>]*>(?P<desc>.*?)</p>",
    re.IGNORECASE | re.DOTALL,
)

# A title carried on a known "service title" class, blurb in a sibling.
_CLASS_CARD_RE = re.compile(
    r'<(?:div|li|article)\b[^>]*class="[^"]*(?:service|feature|offering|card)[^"]*"[^>]*>'
    r"(?P<block>.*?)</(?:div|li|article)>",
    re.IGNORECASE | re.DOTALL,
)
_BLOCK_TITLE_RE = re.compile(
    r"<(?:h[2-6]|strong|b|span)\b[^>]*>(?P<title>.*?)</(?:h[2-6]|strong|b|span)>",
    re.IGNORECASE | re.DOTALL,
)
_BLOCK_DESC_RE = re.compile(r"<p\b[^>]*>(?P<desc>.*?)</p>", re.IGNORECASE | re.DOTALL)

# Definition list: <dt>name</dt><dd>blurb</dd>
_DL_RE = re.compile(
    r"<dt\b[^>]*>(?P<title>.*?)</dt>\s*<dd\b[^>]*>(?P<desc>.*?)</dd>",
    re.IGNORECASE | re.DOTALL,
)

# Inline "Name — description" / "Name: description" inside a list item.
_LI_RE = re.compile(r"<li\b[^>]*>(?P<body>.*?)</li>", re.IGNORECASE | re.DOTALL)
_INLINE_SPLIT = re.compile(r"\s*(?:[–—:]|\s-\s)\s*")


def _add(pairs: list, seen: set, name: str, desc: str) -> None:
    name = _clean_name(name)
    if not name:
        return
    key = name.lower()
    if key in seen:
        return
    seen.add(key)
    pairs.append((name, _clean_desc(desc, name=name)))


def _from_cards(html: str, pairs: list, seen: set) -> None:
    for m in _CARD_RE.finditer(html):
        _add(pairs, seen, m.group("title"), m.group("desc"))


def _from_class_cards(html: str, pairs: list, seen: set) -> None:
    for m in _CLASS_CARD_RE.finditer(html):
        block = m.group("block")
        tm = _BLOCK_TITLE_RE.search(block)
        if not tm:
            continue
        dm = _BLOCK_DESC_RE.search(block)
        desc = dm.group("desc") if dm else ""
        if not desc:
            # blurb might be loose text after the title within the block
            after = block[tm.end() :]
            desc = after
        _add(pairs, seen, tm.group("title"), desc)


def _from_faqs(html: str, pairs: list, seen: set) -> None:
    # Q in a heading/dt/strong, A in the following <p>/<dd>.
    q_re = re.compile(
        r"<(?:h[2-6]|dt|summary|strong|b)\b[^>]*>(?P<q>.*?)</(?:h[2-6]|dt|summary|strong|b)>\s*"
        r"(?:<[^/p][^>]*>\s*)*"
        r"<(?:p|dd|div)\b[^>]*>(?P<a>.*?)</(?:p|dd|div)>",
        re.IGNORECASE | re.DOTALL,
    )
    for m in q_re.finditer(html):
        q = _strip_tags(m.group("q"))
        if not _FAQ_LEAD.match(q):
            continue
        # Use the question (trimmed of the leading "What is …") as the service
        # name when it reads like one; else keep the whole question.
        name = q.rstrip(" ?")
        _add(pairs, seen, name, m.group("a"))


def _from_dl(html: str, pairs: list, seen: set) -> None:
    for m in _DL_RE.finditer(html):
        _add(pairs, seen, m.group("title"), m.group("desc"))


def _from_list_items(html: str, pairs: list, seen: set) -> None:
    for m in _LI_RE.finditer(html):
        body = m.group("body")
        # split a bolded title from the rest, or split on a dash/colon.
        bt = _BLOCK_TITLE_RE.search(body)
        if bt:
            name = bt.group("title")
            desc = body[bt.end() :]
            _add(pairs, seen, name, desc)
            continue
        text = _strip_tags(body)
        parts = _INLINE_SPLIT.split(text, maxsplit=1)
        if len(parts) == 2:
            _add(pairs, seen, parts[0], parts[1])


def _scope_to_services_section(html: str) -> str:
    """If the page has an explicit services/menu/FAQ region, prefer parsing that
    (cuts noise from hero/footer). Best-effort; returns full html on no match."""
    m = re.search(
        r'<(section|div)\b[^>]*(?:id|class)="[^"]*'
        r'(?:service|offering|what-we|menu|faq)[^"]*"[^>]*>(?P<body>.*)',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        # take a generous window after the marker (don't try to balance tags)
        return m.group("body")[:20000]
    return html


def extract(rec: dict, ctx) -> dict:
    html = getattr(ctx, "html", None)
    if not html:
        return {}

    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()

    # Run each shape inside its own guard so one malformed region can't kill the
    # rest (defense in depth even though the dispatch also catches).
    region = html
    try:
        region = _scope_to_services_section(html)
    except Exception:
        region = html

    for fn in (_from_cards, _from_dl, _from_class_cards, _from_faqs, _from_list_items):
        try:
            fn(region, pairs, seen)
        except Exception:
            continue
        if len(pairs) >= _MAX_SERVICES:
            break

    # If scoping found nothing, widen to the whole page once.
    if not pairs and region is not html:
        for fn in (_from_cards, _from_dl, _from_class_cards, _from_faqs, _from_list_items):
            try:
                fn(html, pairs, seen)
            except Exception:
                continue
            if len(pairs) >= _MAX_SERVICES:
                break

    if not pairs:
        return {}

    pairs = pairs[:_MAX_SERVICES]
    names = [n for n, _ in pairs]
    descs = [d for _, d in pairs]

    out: dict = {"services": "|".join(names)}
    # Only emit descriptions if at least one real blurb exists; keep parallel
    # (index-aligned) with names so the builder can zip them.
    if any(descs):
        out["service_descriptions"] = "|".join(descs)
    return out

"""
Photo-URL extractor — collect 4-5 usable, content-sized image URLs from the
business's already-fetched homepage so the downstream website builder can drop
in REAL photos instead of falling back to stock art (the single biggest demo
quality unlock).

What it does (pure, offline, no network — reads ctx.html only):
  * Pulls <img> sources (src, data-src/data-lazy-src/data-original lazy attrs,
    and the first/largest candidate from srcset), plus the og:image /
    twitter:image social-card image and CSS background-image: url(...) heroes.
  * Absolutizes every URL against the final page URL (ctx.url).
  * Drops logos / icons / sprites / tracking pixels / avatars / spacers by
    filename + alt/class hints, and by tiny declared width/height when present.
  * Prefers the social-card image and images that live in a hero/header/gallery
    context, then de-dupes and keeps the best 5.
  * Returns {"photo_urls": "<url>|<url>|..."} (pipe-joined absolute URLs), or
    {} when nothing usable is found.

Stdlib + regex only — no HTML-parser dependency (uses ctx.soup only if bs4 was
already present, with a full regex fallback when ctx.soup is None).
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

NAME = "photos"

# How many image URLs to keep at most (contract: 4-5 usable images).
_MAX_PHOTOS = 5

# Image extensions we accept as real content photos. SVG/ICO/GIF are excluded:
# they are overwhelmingly logos, icons, sprites, or tracking pixels.
_PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp", ".avif")

# Substrings (in the URL path or the alt/class hint) that mark an image as
# chrome rather than a real content photo. Matched case-insensitively.
_JUNK_HINTS = (
    "logo",
    "icon",
    "favicon",
    "sprite",
    "spacer",
    "pixel",
    "tracking",
    "track.",
    "1x1",
    "blank.",
    "transparent",
    "placeholder",
    "avatar",
    "badge",
    "btn",
    "button",
    "arrow",
    "bullet",
    "divider",
    "separator",
    "loader",
    "loading",
    "spinner",
    "social",
    "facebook",
    "instagram",
    "twitter",
    "linkedin",
    "youtube",
    "tiktok",
    "yelp",
    "google-play",
    "app-store",
    "appstore",
    "payment",
    "visa",
    "mastercard",
    "amex",
    "paypal",
    "stripe",
    "cookie",
    "gdpr",
    "emoji",
    "flag-",
    "/flags/",
    "wp-emoji",
    "gravatar",
    "data:image",  # inline data URIs are never useful
)

# Hint substrings that POSITIVELY mark an image as a hero/gallery content photo.
_GOOD_HINTS = (
    "hero",
    "banner",
    "header-image",
    "slide",
    "slider",
    "carousel",
    "gallery",
    "feature",
    "showcase",
    "portfolio",
    "cover",
    "background",
    "bg-",
    "team-photo",
    "storefront",
    "interior",
    "exterior",
)

# Minimum declared pixel size to accept when width/height are present at all.
# Logos/icons are typically <= ~120px; content photos are large.
_MIN_DIM = 200

# Pull <img ...> tags whole so we can inspect every attribute together.
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
# Generic attribute scrape: attr="value" | attr='value' | attr=value
_ATTR_RE = re.compile(r"""([a-zA-Z_:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
# og:image / twitter:image style social-card meta tags.
_META_IMG_RE = re.compile(
    r"""<meta\b[^>]*?(?:property|name)\s*=\s*["']?(?:og:image(?::secure_url)?|"""
    r"""twitter:image(?::src)?)["']?[^>]*?content\s*=\s*["']([^"']+)["'][^>]*>""",
    re.IGNORECASE | re.DOTALL,
)
# CSS background-image: url(...) (inline styles + <style> blocks).
_BG_IMG_RE = re.compile(
    r"""background(?:-image)?\s*:\s*[^;{}]*?url\(\s*["']?([^"')]+)["']?\s*\)""", re.IGNORECASE
)


def _attrs(tag: str) -> dict:
    """Parse an <img ...> tag string into a lowercase-keyed attribute dict."""
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(tag):
        key = m.group(1).lower()
        val = m.group(2) or m.group(3) or m.group(4) or ""
        out[key] = val.strip()
    return out


def _first_srcset_url(srcset: str) -> str:
    """First (usually highest-priority) URL out of a srcset attribute."""
    if not srcset:
        return ""
    first = srcset.split(",")[0].strip()
    return first.split()[0].strip() if first else ""


def _looks_junk(url: str, hint: str) -> bool:
    """True if the URL or its alt/class hint marks it as chrome, not a photo."""
    blob = (url + " " + (hint or "")).lower()
    return any(j in blob for j in _JUNK_HINTS)


def _has_photo_ext(url: str) -> bool:
    """True if the URL path ends in a real-photo image extension.

    Query strings (CDN sizing params) are tolerated. Extension-less URLs are
    NOT accepted from <img> generic scraping, but ARE accepted for og:image /
    background images where the caller vouches for them.
    """
    path = urlparse(url).path.lower()
    return path.endswith(_PHOTO_EXT)


def _to_int(val: str) -> int | None:
    """Parse a declared width/height attribute to int, ignoring %/px/junk."""
    if not val:
        return None
    m = re.match(r"\s*(\d+)", str(val))
    return int(m.group(1)) if m else None


def _too_small(attrs: dict) -> bool:
    """True only when BOTH declared dims are present and clearly icon-sized.

    We require width/height to actually be there before rejecting — most photos
    omit them, and we don't want to drop a good image just because it has no
    declared size.
    """
    w = _to_int(attrs.get("width", ""))
    h = _to_int(attrs.get("height", ""))
    if w is not None and w < _MIN_DIM:
        return True
    if h is not None and h < _MIN_DIM:
        return True
    return False


def _img_candidates_from_html(html: str):
    """Yield (raw_url, hint, declared_too_small) for every <img> in raw HTML."""
    for tag in _IMG_TAG_RE.findall(html):
        attrs = _attrs(tag)
        raw = (
            attrs.get("src")
            or attrs.get("data-src")
            or attrs.get("data-lazy-src")
            or attrs.get("data-original")
            or _first_srcset_url(attrs.get("srcset", ""))
            or _first_srcset_url(attrs.get("data-srcset", ""))
        )
        if not raw:
            continue
        hint = " ".join(attrs.get(k, "") for k in ("alt", "class", "id", "title"))
        yield raw, hint, _too_small(attrs)


def _img_candidates_from_soup(soup):
    """Yield (raw_url, hint, declared_too_small) using bs4 when available."""
    for img in soup.find_all("img"):
        raw = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("data-original")
            or _first_srcset_url(img.get("srcset", "") or "")
            or _first_srcset_url(img.get("data-srcset", "") or "")
        )
        if not raw:
            continue
        cls = img.get("class") or []
        if isinstance(cls, (list, tuple)):
            cls = " ".join(cls)
        hint = " ".join(
            str(x or "") for x in (img.get("alt"), cls, img.get("id"), img.get("title"))
        )
        attrs = {"width": img.get("width", ""), "height": img.get("height", "")}
        yield str(raw), hint, _too_small(attrs)


def extract(rec: dict, ctx) -> dict:
    """Collect up to 5 usable, absolutized content-photo URLs from ctx.html.

    Returns {"photo_urls": "url|url|..."} or {} when nothing usable is found.
    Never raises (risky parsing is guarded); never fetches the network.
    """
    html = getattr(ctx, "html", None)
    if not html:
        return {}
    base = getattr(ctx, "url", "") or (rec or {}).get("website") or ""

    # Scored candidates, best score first, insertion order preserved within a tie.
    # score: og/twitter card = 3, hero/gallery hint = 2, plain content = 1.
    seen: set[str] = set()
    scored: list[tuple[int, int, str]] = []  # (score, order, url)
    order = 0

    def _consider(
        raw: str, hint: str, score: int, *, require_ext: bool, declared_too_small: bool = False
    ) -> None:
        nonlocal order
        if not raw:
            return
        raw = raw.strip()
        if not raw or raw.lower().startswith("data:"):
            return
        try:
            url = urljoin(base, raw) if base else raw
        except Exception:
            return
        if not url.lower().startswith(("http://", "https://")):
            return
        if _looks_junk(url, hint):
            return
        if declared_too_small:
            return
        if require_ext and not _has_photo_ext(url):
            return
        # Bump score when the hint/url positively reads as a hero/gallery image.
        blob = (url + " " + (hint or "")).lower()
        if any(g in blob for g in _GOOD_HINTS):
            score = max(score, 2)
        key = url.split("#")[0]
        if key in seen:
            return
        seen.add(key)
        scored.append((score, order, url))
        order += 1

    # 1) Social-card image(s): highest confidence it's a real, sized photo.
    try:
        for m in _META_IMG_RE.finditer(html):
            _consider(m.group(1), "og:image hero", 3, require_ext=False)
    except Exception:
        pass

    # 2) <img> tags (bs4 if present, else regex). Require a photo extension here
    #    because generic <img> scraping otherwise pulls in extension-less chrome.
    try:
        soup = getattr(ctx, "soup", None)
        gen = (
            _img_candidates_from_soup(soup) if soup is not None else _img_candidates_from_html(html)
        )
        for raw, hint, small in gen:
            _consider(raw, hint, 1, require_ext=True, declared_too_small=small)
    except Exception:
        # Fall back to the regex scan if soup iteration blew up mid-stream.
        try:
            for raw, hint, small in _img_candidates_from_html(html):
                _consider(raw, hint, 1, require_ext=True, declared_too_small=small)
        except Exception:
            pass

    # 3) CSS background-image heroes (inline + <style>). Require a photo ext so a
    #    gradient/data-uri/sprite background isn't mistaken for a photo.
    try:
        for m in _BG_IMG_RE.finditer(html):
            _consider(m.group(1), "background hero", 2, require_ext=True)
    except Exception:
        pass

    if not scored:
        return {}

    scored.sort(key=lambda t: (-t[0], t[1]))
    urls = [u for _, _, u in scored[:_MAX_PHOTOS]]
    return {"photo_urls": "|".join(urls)}

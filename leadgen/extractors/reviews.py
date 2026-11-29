"""
Reviews extractor (P7) — mine social-proof facts out of the homepage HTML.

Real businesses sprinkle their star rating, review count, and a few customer
quotes across the page in two main forms:

  1. schema.org structured data (JSON-LD or microdata):
       AggregateRating  -> ratingValue + reviewCount/ratingCount
       Review           -> reviewBody (+ optional Review.reviewRating)
     This is the highest-confidence source and is mined first.

  2. Plain visible copy / testimonial walls:
       "4.8 stars", "rated 4.9 out of 5", "(127 reviews)", "Based on 312 reviews"
       <blockquote>"Best plumber in town!" — Jane D.</blockquote>
     A best-effort fallback when there is no structured data.

We also note when the page LINKS to Google / Yelp / BBB review profiles — a hint
that real reviews exist off-site even if no numbers are printed on the homepage —
but the export columns are only the three facts below, so a bare link with no
visible numbers contributes nothing on its own (we leave the cell blank rather
than invent a rating).

Output rec keys (line up 1:1 with the Phase-A export columns):
  reviews_rating   "4.8"
  reviews_count    "127"
  reviews_quotes   "quote one|quote two|quote three"

Pure + offline: reads ctx.html only, never fetches the network, never raises to
the caller (every risky parse is wrapped). Returns {} when nothing is found so a
blank cell is left rather than clobbering anything.
"""

from __future__ import annotations

import html as _htmlmod
import json
import re

NAME = "reviews"

# How many review quotes we are willing to surface (the contract says 2-3).
_MAX_QUOTES = 3
# A quote shorter than this is noise ("Great!"); longer than this is probably a
# paragraph of body copy, not a punchy testimonial.
_QUOTE_MIN = 12
_QUOTE_MAX = 240
# Plausible star-rating bounds (5-star scale).
_RATING_MIN = 0.0
_RATING_MAX = 5.0


# ── small shared helpers ───────────────────────────────────────────────────────


def _clean_text(s: str) -> str:
    """Unescape HTML entities and collapse whitespace; strip wrapping quotes."""
    if not s:
        return ""
    s = _htmlmod.unescape(str(s))
    s = re.sub(r"\s+", " ", s).strip()
    # Strip a single layer of wrapping straight/smart quotes.
    s = s.strip("“”‘’\"'").strip()
    return s


def _fmt_rating(val) -> str:
    """Render a rating value as a compact string, or '' if implausible."""
    try:
        f = float(str(val).strip().replace(",", "."))
    except (TypeError, ValueError):
        return ""
    if not (_RATING_MIN < f <= _RATING_MAX):
        return ""
    # Keep one decimal place but drop a pointless trailing ".0".
    txt = f"{f:.1f}"
    if txt.endswith(".0"):
        txt = txt[:-2]
    return txt


def _fmt_count(val) -> str:
    """Render a review-count value as a plain integer string, or '' if not a
    sensible positive integer."""
    try:
        n = int(float(str(val).strip().replace(",", "")))
    except (TypeError, ValueError):
        return ""
    if n <= 0 or n > 10_000_000:
        return ""
    return str(n)


# ── JSON-LD (schema.org) ───────────────────────────────────────────────────────

_JSONLD_RE = re.compile(
    r'<script[^>]+type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def _iter_jsonld_objects(html: str):
    """Yield every dict found in any JSON-LD <script> block, recursing into
    @graph, arrays, and nested values. Tolerates broken/partial blocks."""
    for raw in _JSONLD_RE.findall(html or ""):
        blob = _htmlmod.unescape(raw).strip()
        if not blob:
            continue
        try:
            data = json.loads(blob)
        except Exception:
            continue
        # FIFO queue so nodes are yielded in document order (matters for the
        # order of Review quotes).
        queue = [data]
        seen = 0
        while queue and seen < 5000:
            seen += 1
            node = queue.pop(0)
            if isinstance(node, dict):
                yield node
                queue.extend(node.values())
            elif isinstance(node, list):
                queue.extend(node)


def _types(node: dict) -> set:
    """The set of @type tokens on a node, lower-cased."""
    t = node.get("@type")
    if isinstance(t, str):
        return {t.lower()}
    if isinstance(t, list):
        return {str(x).lower() for x in t}
    return set()


def _rating_from_node(node: dict):
    """Pull (ratingValue, reviewCount) out of an AggregateRating-shaped dict."""
    rv = node.get("ratingValue")
    cnt = node.get("reviewCount")
    if cnt in (None, ""):
        cnt = node.get("ratingCount")
    return rv, cnt


def _parse_jsonld(html: str) -> dict:
    """Mine rating/count/quotes from schema.org JSON-LD. Returns a partial dict
    with any of reviews_rating / reviews_count / reviews_quotes that were found."""
    out: dict = {}
    quotes: list[str] = []
    for node in _iter_jsonld_objects(html):
        if not isinstance(node, dict):
            continue
        types = _types(node)

        # AggregateRating, either standalone or nested under a business's
        # "aggregateRating" key.
        agg = None
        if "aggregaterating" in types:
            agg = node
        elif isinstance(node.get("aggregateRating"), dict):
            agg = node["aggregateRating"]
        if isinstance(agg, dict):
            rv, cnt = _rating_from_node(agg)
            if "reviews_rating" not in out:
                r = _fmt_rating(rv)
                if r:
                    out["reviews_rating"] = r
            if "reviews_count" not in out:
                c = _fmt_count(cnt)
                if c:
                    out["reviews_count"] = c

        # Review nodes -> reviewBody quotes.
        if "review" in types:
            body = node.get("reviewBody") or node.get("description")
            q = _clean_text(body or "")
            if _QUOTE_MIN <= len(q) <= _QUOTE_MAX and q not in quotes:
                quotes.append(q)

    if quotes:
        out["reviews_quotes"] = "|".join(quotes[:_MAX_QUOTES])
    return out


# ── microdata (itemprop) fallback for AggregateRating ──────────────────────────

_ITEMPROP_RE = re.compile(
    r'itemprop\s*=\s*["\']({prop})["\'][^>]*?'
    r'(?:content\s*=\s*["\']([^"\']+)["\']|>\s*([^<]+))',
    re.IGNORECASE,
)


def _microdata_value(html: str, prop: str) -> str:
    """First value of an itemprop=<prop> (content="" attr or inner text)."""
    pat = re.compile(
        r'itemprop\s*=\s*["\']' + re.escape(prop) + r'["\'][^>]*?'
        r'(?:content\s*=\s*["\']([^"\']+)["\']|>\s*([^<]+))',
        re.IGNORECASE,
    )
    m = pat.search(html or "")
    if not m:
        return ""
    return (m.group(1) or m.group(2) or "").strip()


def _parse_microdata(html: str) -> dict:
    """Best-effort schema.org microdata (itemprop) rating/count."""
    out: dict = {}
    r = _fmt_rating(_microdata_value(html, "ratingValue"))
    if r:
        out["reviews_rating"] = r
    c = _microdata_value(html, "reviewCount") or _microdata_value(html, "ratingCount")
    c = _fmt_count(c)
    if c:
        out["reviews_count"] = c
    return out


# ── visible-text rating / count ────────────────────────────────────────────────


def _strip_tags(html: str) -> str:
    text = re.sub(
        r"<(script|style)\b[^>]*>.*?</\1>", " ", html or "", flags=re.IGNORECASE | re.DOTALL
    )
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", _htmlmod.unescape(text)).strip()


# "4.8 out of 5", "4.9 / 5", "rated 4.7 stars".
_RATING_TEXT_RE = re.compile(
    r"\b([0-5](?:\.\d)?)\s*(?:out\s+of\s+5|/\s*5|stars?\b)",
    re.IGNORECASE,
)
_RATED_PREFIX_RE = re.compile(
    r"\brated\s+([0-5](?:\.\d)?)\b",
    re.IGNORECASE,
)
# "(127 reviews)", "based on 312 reviews", "1,024 reviews", "89 ratings".
_COUNT_TEXT_RE = re.compile(
    r"\b((?:\d{1,3}(?:,\d{3})+|\d+))\s*(?:\+\s*)?(?:customer\s+|google\s+|verified\s+)?"
    r"(?:reviews?|ratings?)\b",
    re.IGNORECASE,
)


def _parse_visible(html: str) -> dict:
    """Best-effort rating/count scraped from visible copy."""
    out: dict = {}
    text = _strip_tags(html)
    if not text:
        return out

    m = _RATING_TEXT_RE.search(text) or _RATED_PREFIX_RE.search(text)
    if m:
        r = _fmt_rating(m.group(1))
        if r:
            out["reviews_rating"] = r

    m = _COUNT_TEXT_RE.search(text)
    if m:
        c = _fmt_count(m.group(1))
        if c:
            out["reviews_count"] = c
    return out


# ── visible-text quotes (testimonials) ─────────────────────────────────────────

_BLOCKQUOTE_RE = re.compile(r"<blockquote\b[^>]*>(.*?)</blockquote>", re.IGNORECASE | re.DOTALL)
_TESTIMONIAL_RE = re.compile(
    r'<(?:p|div|span|q|li)\b[^>]*class\s*=\s*["\'][^"\']*'
    r'(?:testimonial|review|quote)[^"\']*["\'][^>]*>(.*?)</(?:p|div|span|q|li)>',
    re.IGNORECASE | re.DOTALL,
)


def _parse_quotes_visible(html: str) -> list[str]:
    """Pull a few short customer quotes from <blockquote> / testimonial markup.

    Splits off any trailing attribution ("— Jane D.") so the stored quote is the
    sentence the customer said, not the byline."""
    quotes: list[str] = []
    seen: set = set()
    for pat in (_BLOCKQUOTE_RE, _TESTIMONIAL_RE):
        for raw in pat.findall(html or ""):
            inner = re.sub(r"<[^>]+>", " ", raw)
            q = _clean_text(inner)
            # Drop a trailing "— Name" / "- Name, Company" attribution.
            q = re.split(r"\s*[—–\-]{1,2}\s+\S", q, maxsplit=1)[0].strip()
            q = q.strip("“”‘’\"'").strip()
            if not (_QUOTE_MIN <= len(q) <= _QUOTE_MAX):
                continue
            key = q.lower()
            if key in seen:
                continue
            seen.add(key)
            quotes.append(q)
            if len(quotes) >= _MAX_QUOTES:
                return quotes
    return quotes


# ── orchestration ──────────────────────────────────────────────────────────────


def extract(rec: dict, ctx) -> dict:
    html = getattr(ctx, "html", None)
    if not html:
        return {}

    out: dict = {}

    # 1) JSON-LD — highest confidence; fills rating/count/quotes.
    try:
        jl = _parse_jsonld(html)
        for k, v in jl.items():
            if v:
                out[k] = v
    except Exception:
        pass

    # 2) microdata fallback for any rating/count JSON-LD missed.
    try:
        md = _parse_microdata(html)
        for k, v in md.items():
            if v and k not in out:
                out[k] = v
    except Exception:
        pass

    # 3) visible-copy fallback for any rating/count still missing.
    try:
        if "reviews_rating" not in out or "reviews_count" not in out:
            vis = _parse_visible(html)
            for k, v in vis.items():
                if v and k not in out:
                    out[k] = v
    except Exception:
        pass

    # 4) visible testimonial quotes if JSON-LD had none.
    try:
        if "reviews_quotes" not in out:
            qs = _parse_quotes_visible(html)
            if qs:
                out["reviews_quotes"] = "|".join(qs)
    except Exception:
        pass

    return out

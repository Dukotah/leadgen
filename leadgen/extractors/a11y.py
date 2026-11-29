"""
a11y extractor — score a lead's homepage for accessibility (ADA) risk from the
ALREADY-FETCHED homepage HTML and write the result to the lead record.

The point is a new lead SEGMENT: "the site looks fine but fails accessibility =
vulnerable to ADA / Title-III lawsuits." This is a pure-Python heuristic over the
raw HTML string (regex + stdlib only) — NO new dependency, NO headless browser,
NO BeautifulSoup, and NO network (reads ctx.html only, the same homepage the
audit step already fetched).

It writes four contract fields onto the lead (another system reads these columns):

    a11y_score        int 0–100 (100 = clean). Start 100, subtract weighted
                      penalties, floor at 0.
    a11y_violations   int — total count of failed checks (sum of occurrences).
    a11y_severity     one of: "none" | "moderate" | "serious" | "critical".
    a11y_top_issues   up to 3 human-readable issue labels, highest-penalty first,
                      joined with "; " (empty string when none).

Severity by score:  >=90 none; 75–89 moderate; 50–74 serious; <50 critical.

When the HTML is missing / empty / unscannable, all four fields are set to the
BLANK string ("") so downstream can tell "not scanned" apart from "perfect".

Heuristics are intentionally conservative (favor not crying wolf): every check is
wrapped, counts are capped, and anything ambiguous is skipped rather than guessed.
"""

from __future__ import annotations

import re

NAME = "a11y"

# Severity thresholds (inclusive lower bound -> label), highest first.
_SEVERITY = (
    (90, "none"),
    (75, "moderate"),
    (50, "serious"),
    (0, "critical"),
)


def _severity_for(score: int) -> str:
    for floor, label in _SEVERITY:
        if score >= floor:
            return label
    return "critical"


# ── individual checks ────────────────────────────────────────────────────────
# Each check returns (count, penalty, label). count == 0 means "did not trigger".
# penalty is the TOTAL (already capped) point deduction the check contributes.

_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_VIEWPORT_RE = re.compile(r"<meta\b[^>]*\bname\s*=\s*['\"]?viewport['\"]?[^>]*>", re.IGNORECASE)
_H1_RE = re.compile(r"<h1\b", re.IGNORECASE)
_A_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_BTN_RE = re.compile(r"<button\b([^>]*)>(.*?)</button>", re.IGNORECASE | re.DOTALL)
_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_SELECT_RE = re.compile(r"<select\b[^>]*>", re.IGNORECASE)
_TEXTAREA_RE = re.compile(r"<textarea\b[^>]*>", re.IGNORECASE)
_LABEL_FOR_RE = re.compile(r"<label\b[^>]*\bfor\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
_TABINDEX_RE = re.compile(r"\btabindex\s*=\s*['\"]?(\d+)", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


def _has_attr(tag: str, attr: str) -> bool:
    """True if `attr` appears as an attribute name in this single tag string."""
    return re.search(r"\b" + re.escape(attr) + r"\b", tag, re.IGNORECASE) is not None


def _attr_val(tag: str, attr: str) -> str:
    m = re.search(r"\b" + re.escape(attr) + r"\s*=\s*(['\"])(.*?)\1", tag, re.IGNORECASE)
    if m:
        return m.group(2)
    m = re.search(r"\b" + re.escape(attr) + r"\s*=\s*([^\s>]+)", tag, re.IGNORECASE)
    return m.group(1) if m else ""


def _check_images_alt(html: str):
    bad = sum(1 for tag in _IMG_RE.findall(html) if not _has_attr(tag, "alt"))
    return bad, min(bad * 5, 25), "Images missing alt text"


def _check_form_labels(html: str):
    label_fors = {v.strip().lower() for v in _LABEL_FOR_RE.findall(html)}
    bad = 0
    # <input> (excluding hidden/submit/button), <select>, <textarea>
    fields: list[str] = []
    for tag in _INPUT_RE.findall(html):
        t = _attr_val(tag, "type").strip().lower()
        if t in ("hidden", "submit", "button", "image", "reset"):
            continue
        fields.append(tag)
    fields.extend(_SELECT_RE.findall(html))
    fields.extend(_TEXTAREA_RE.findall(html))
    for tag in fields:
        if _has_attr(tag, "aria-label") or _has_attr(tag, "aria-labelledby"):
            continue
        if _has_attr(tag, "title"):
            continue
        fid = _attr_val(tag, "id").strip().lower()
        if fid and fid in label_fors:
            continue
        bad += 1
    return bad, min(bad * 6, 24), "Form fields without labels"


def _check_html_lang(html: str):
    m = _HTML_TAG_RE.search(html)
    if m and not _has_attr(m.group(0), "lang"):
        return 1, 10, "No page language set"
    return 0, 0, "No page language set"


def _check_title(html: str):
    m = _TITLE_RE.search(html)
    if not m or not _TAG_RE.sub("", m.group(1)).strip():
        return 1, 8, "Missing page title"
    return 0, 0, "Missing page title"


def _check_viewport(html: str):
    if not _VIEWPORT_RE.search(html):
        return 1, 8, "Not mobile-accessible (no viewport)"
    return 0, 0, "Not mobile-accessible (no viewport)"


def _link_has_text(attrs: str, inner: str) -> bool:
    if _has_attr(attrs, "aria-label") or _has_attr(attrs, "aria-labelledby"):
        return True
    if _has_attr(attrs, "title"):
        return True
    # Any image inside with a non-empty alt gives the link a name.
    for img in _IMG_RE.findall(inner):
        if _attr_val(img, "alt").strip():
            return True
    text = _TAG_RE.sub("", inner).replace("&nbsp;", " ").strip()
    return bool(text)


def _check_link_text(html: str):
    bad = 0
    for attrs, inner in _A_RE.findall(html):
        if not _link_has_text(attrs, inner):
            bad += 1
    return bad, min(bad * 4, 16), "Links with no readable text"


def _check_h1(html: str):
    if not _H1_RE.search(html):
        return 1, 6, "No main heading (H1)"
    return 0, 0, "No main heading (H1)"


def _check_button_names(html: str):
    bad = 0
    for attrs, inner in _BTN_RE.findall(html):
        if _has_attr(attrs, "aria-label") or _has_attr(attrs, "aria-labelledby"):
            continue
        if _has_attr(attrs, "title"):
            continue
        text = _TAG_RE.sub("", inner).replace("&nbsp;", " ").strip()
        has_img_alt = any(_attr_val(img, "alt").strip() for img in _IMG_RE.findall(inner))
        if not text and not has_img_alt:
            bad += 1
    return bad, min(bad * 4, 12), "Buttons with no label"


def _check_tabindex(html: str):
    for v in _TABINDEX_RE.findall(html):
        try:
            if int(v) >= 1:
                return 1, 5, "Broken keyboard navigation order"
        except ValueError:
            continue
    return 0, 0, "Broken keyboard navigation order"


_CHECKS = (
    _check_images_alt,
    _check_form_labels,
    _check_html_lang,
    _check_title,
    _check_viewport,
    _check_link_text,
    _check_h1,
    _check_button_names,
    _check_tabindex,
)


def scan(html: str | None) -> dict:
    """Pure heuristic scan. Returns the four contract fields as a dict.

    Blank strings for all four when html is missing/empty/unscannable so callers
    can distinguish "not scanned" from "perfect score".
    """
    if not html or not isinstance(html, str) or not html.strip():
        return {
            "a11y_score": "",
            "a11y_violations": "",
            "a11y_severity": "",
            "a11y_top_issues": "",
        }

    total_violations = 0
    penalty_sum = 0
    triggered: list[tuple[int, str]] = []  # (penalty, label) for triggered checks
    for check in _CHECKS:
        try:
            count, penalty, label = check(html)
        except Exception:
            # A single check misbehaving never sinks the whole scan.
            continue
        if count > 0:
            total_violations += count
            penalty_sum += penalty
            triggered.append((penalty, label))

    score = max(0, 100 - penalty_sum)
    severity = _severity_for(score)

    # Top 3 issues by penalty contributed, descending; ties keep check order
    # (stable sort over the order they were appended).
    top = sorted(triggered, key=lambda t: t[0], reverse=True)[:3]
    top_issues = "; ".join(label for _, label in top)

    return {
        "a11y_score": int(score),
        "a11y_violations": int(total_violations),
        "a11y_severity": severity,
        "a11y_top_issues": top_issues,
    }


def extract(rec: dict, ctx) -> dict:
    """Scan ctx.html and return the four a11y_* contract fields.

    Never raises (soft-error dispatch style); returns blank fields when the
    homepage HTML is missing so "not scanned" is distinguishable from "perfect".
    """
    html = getattr(ctx, "html", None)
    try:
        return scan(html)
    except Exception:
        return {
            "a11y_score": "",
            "a11y_violations": "",
            "a11y_severity": "",
            "a11y_top_issues": "",
        }

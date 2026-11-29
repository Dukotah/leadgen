"""
Business-hours extractor (item P4).

Mines opening hours out of the already-fetched homepage HTML and writes a single
normalized human-readable string onto the lead's ``hours`` field, e.g.::

    "Mon-Fri 9-5; Sat 10-2"

It looks in three places, best-confidence first, and stops at the first that
yields a usable result:

  (a) schema.org structured data — JSON-LD ``openingHours`` /
      ``openingHoursSpecification`` and the equivalent microdata attributes;
  (b) free-text patterns such as "Mon-Fri 9-5", "Monday: 9:00 AM - 5:00 PM",
      "Mon - Fri: 9am to 5pm";
  (c) simple hours tables — a ``<tr>``/``<td>`` row pairing a weekday with a
      time range.

Pure + offline: reads ``ctx.html`` only, never touches the network, and never
raises to the caller (every risky parse is wrapped). Returns ``{}`` when nothing
usable is found so the dispatch's "don't clobber with empty" guard applies.

Stdlib only (re/json) — no new dependencies, no HTML-parser requirement.
"""

from __future__ import annotations

import json
import re

NAME = "hours"

# Canonical 3-letter day labels in week order; the index is used to group and
# collapse consecutive days into ranges ("Mon-Fri").
_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_DAY_INDEX = {d.lower(): i for i, d in enumerate(_DAYS)}

# Every spelling we accept for a weekday -> canonical index 0..6.
_DAY_ALIASES = {
    "mon": 0,
    "monday": 0,
    "mo": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "tu": 1,
    "wed": 2,
    "weds": 2,
    "wednesday": 2,
    "we": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "th": 3,
    "fri": 4,
    "friday": 4,
    "fr": 4,
    "sat": 5,
    "saturday": 5,
    "sa": 5,
    "sun": 6,
    "sunday": 6,
    "su": 6,
}

# schema.org / Google "Day" URIs and 2-letter codes used in openingHours strings.
_SCHEMA_DAY = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
    "mo": 0,
    "tu": 1,
    "we": 2,
    "th": 3,
    "fr": 4,
    "sa": 5,
    "su": 6,
}

_DAY_ALT = (
    r"mon(?:day)?|tues?(?:day)?|wed(?:nesday|s)?|thur?s?(?:day)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?"
)

# A clock time: "9", "9:30", "9am", "9:30 PM", "0900" tolerated loosely.
_TIME = r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?"
# A range separator between two times: -, –, —, "to".
_SEP = r"\s*(?:-|–|—|to|until|till|til|thru)\s*"

# Free-text: "<day>[ - <day>][:] <time> - <time>" — handles single days and ranges.
_TEXT_RANGE_RE = re.compile(
    r"(?P<d1>" + _DAY_ALT + r")"
    r"(?:\s*(?:-|–|—|to|through|thru)\s*(?P<d2>" + _DAY_ALT + r"))?"
    r"\s*[:–—\-]?\s*"
    r"(?P<t1>" + _TIME + r")" + _SEP + r"(?P<t2>" + _TIME + r")",
    re.IGNORECASE,
)

# "<day>[ - <day>]: closed"
_TEXT_CLOSED_RE = re.compile(
    r"(?P<d1>" + _DAY_ALT + r")"
    r"(?:\s*(?:-|–|—|to|through|thru)\s*(?P<d2>" + _DAY_ALT + r"))?"
    r"\s*[:–—\-]?\s*closed",
    re.IGNORECASE,
)

# Strip tags so free-text scanning sees "Mon: 9-5" instead of markup noise.
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t ]+")


def _norm_time(t: str) -> str:
    """Collapse a clock time to a compact label: "9:00 AM" -> "9", "5:30 pm" ->
    "5:30p", "13:00" -> "13". Returns "" if unparseable."""
    t = (t or "").strip().lower().replace(".", "")
    if not t:
        return ""
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
    if not m:
        return ""
    hour = int(m.group(1))
    minute = m.group(2)
    ap = m.group(3)
    # "0900" style (4 digits, no colon) -> treat as HHMM.
    if minute is None and len(m.group(1)) == 4:
        s = m.group(1)
        hour, minute = int(s[:2]), s[2:]
    if hour > 24:
        return ""
    label = str(hour)
    if minute and minute != "00":
        label += ":" + minute
    if ap:
        label += "a" if ap == "am" else "p"
    return label


def _day_label(i: int) -> str:
    return _DAYS[i] if 0 <= i < 7 else ""


def _day_range_label(start: int, end: int) -> str:
    """ "Mon-Fri" for a span, "Mon" for one day."""
    if start == end:
        return _day_label(start)
    return f"{_day_label(start)}-{_day_label(end)}"


def _format(slots: dict) -> str:
    """slots: {day_index: time_text}. Collapse consecutive days sharing the same
    time text into ranges and join with "; "."""
    if not slots:
        return ""
    parts: list[str] = []
    days = sorted(slots)
    i = 0
    while i < len(days):
        d = days[i]
        val = slots[d]
        j = i
        # extend the run while next day is consecutive AND has the same value
        while j + 1 < len(days) and days[j + 1] == days[j] + 1 and slots[days[j + 1]] == val:
            j += 1
        parts.append(f"{_day_range_label(d, days[j])} {val}".strip())
        i = j + 1
    return "; ".join(parts)


def _add_slot(slots: dict, day: int, value: str) -> None:
    if 0 <= day <= 6 and value and day not in slots:
        slots[day] = value


# ── (a) schema.org structured data ────────────────────────────────────────────


def _parse_schema_opening_string(s: str, slots: dict) -> None:
    """Parse a schema.org openingHours string like "Mo-Fr 09:00-17:00" or
    "Sa 10:00-14:00" (possibly several space- or comma-separated groups)."""
    if not s:
        return
    for chunk in re.split(r"[;,]\s*", s.strip()):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = re.match(
            r"([A-Za-z]{2,3})(?:\s*-\s*([A-Za-z]{2,3}))?\s+"
            r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})",
            chunk,
        )
        if not m:
            continue
        d1 = _SCHEMA_DAY.get(m.group(1).lower())
        d2 = _SCHEMA_DAY.get((m.group(2) or m.group(1)).lower())
        if d1 is None or d2 is None:
            continue
        val = f"{_norm_time(m.group(3))}-{_norm_time(m.group(4))}"
        for d in _span(d1, d2):
            _add_slot(slots, d, val)


def _span(d1: int, d2: int):
    """Inclusive day span d1..d2, wrapping the week if needed (Fri..Mon)."""
    if d2 >= d1:
        return range(d1, d2 + 1)
    return list(range(d1, 7)) + list(range(0, d2 + 1))


def _schema_day_uri(v) -> int | None:
    """Map a schema.org dayOfWeek value (URI, code, or name) to an index."""
    if not isinstance(v, str):
        return None
    tail = v.rstrip("/").split("/")[-1].split("#")[-1].strip().lower()
    return _SCHEMA_DAY.get(tail)


def _parse_opening_spec(spec, slots: dict) -> None:
    """Parse an openingHoursSpecification object (or list) of the form
    {dayOfWeek, opens, closes}."""
    if isinstance(spec, list):
        for item in spec:
            _parse_opening_spec(item, slots)
        return
    if not isinstance(spec, dict):
        return
    dow = spec.get("dayOfWeek")
    opens = spec.get("opens")
    closes = spec.get("closes")
    if opens is None or closes is None:
        return
    val = f"{_norm_time(str(opens))}-{_norm_time(str(closes))}"
    if val == "-":
        return
    days = dow if isinstance(dow, list) else [dow]
    for d in days:
        idx = _schema_day_uri(d if isinstance(d, str) else "")
        if idx is None and isinstance(d, dict):
            idx = _schema_day_uri(d.get("@id") or d.get("name") or "")
        if idx is not None:
            _add_slot(slots, idx, val)


def _walk_jsonld(obj, slots: dict) -> None:
    """Recursively pull openingHours / openingHoursSpecification out of a parsed
    JSON-LD blob (objects nest arbitrarily via @graph etc.)."""
    if isinstance(obj, list):
        for item in obj:
            _walk_jsonld(item, slots)
        return
    if not isinstance(obj, dict):
        return
    oh = obj.get("openingHours")
    if isinstance(oh, str):
        _parse_schema_opening_string(oh, slots)
    elif isinstance(oh, list):
        for s in oh:
            if isinstance(s, str):
                _parse_schema_opening_string(s, slots)
    spec = obj.get("openingHoursSpecification")
    if spec is not None:
        _parse_opening_spec(spec, slots)
    for v in obj.values():
        if isinstance(v, (list, dict)):
            _walk_jsonld(v, slots)


_JSONLD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def _from_schema(html: str) -> dict:
    slots: dict = {}
    for block in _JSONLD_RE.findall(html):
        text = block.strip()
        if not text:
            continue
        try:
            data = json.loads(text)
        except Exception:
            # Some sites concatenate multiple JSON objects in one tag; try to
            # recover individual top-level objects.
            for frag in re.findall(r"\{.*?\}", text, re.DOTALL):
                try:
                    _walk_jsonld(json.loads(frag), slots)
                except Exception:
                    continue
            continue
        _walk_jsonld(data, slots)

    # microdata: itemprop="openingHours" content="Mo-Fr 09:00-17:00"
    for m in re.finditer(
        r'itemprop=["\']openingHours["\'][^>]*?content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    ):
        _parse_schema_opening_string(m.group(1), slots)
    return slots


# ── (b) free-text patterns + (c) simple tables ────────────────────────────────


def _from_text(html: str) -> dict:
    """Strip markup and scan for "<day>[-<day>]: <t1>-<t2>" and "<day>: closed".

    Replacing tags with newlines keeps a table's day and time on the same logical
    line for row-based hours tables (case c) while also catching prose (case b).
    """
    text = _TAG_RE.sub("\n", html)
    text = text.replace(" ", " ").replace("&nbsp;", " ").replace("&amp;", "&")
    slots: dict = {}

    for m in _TEXT_RANGE_RE.finditer(text):
        d1 = _DAY_ALIASES.get(m.group("d1").lower())
        if d1 is None:
            continue
        d2raw = m.group("d2")
        d2 = _DAY_ALIASES.get(d2raw.lower()) if d2raw else d1
        if d2 is None:
            d2 = d1
        t1 = _norm_time(m.group("t1"))
        t2 = _norm_time(m.group("t2"))
        if not t1 or not t2:
            continue
        val = f"{t1}-{t2}"
        for d in _span(d1, d2):
            _add_slot(slots, d, val)

    for m in _TEXT_CLOSED_RE.finditer(text):
        d1 = _DAY_ALIASES.get(m.group("d1").lower())
        if d1 is None:
            continue
        d2raw = m.group("d2")
        d2 = _DAY_ALIASES.get(d2raw.lower()) if d2raw else d1
        if d2 is None:
            d2 = d1
        for d in _span(d1, d2):
            _add_slot(slots, d, "Closed")

    return slots


def extract(rec: dict, ctx) -> dict:
    """Return {"hours": "<normalized text>"} when opening hours are found in the
    homepage HTML, else {}. Never fetches; never raises."""
    html = getattr(ctx, "html", None)
    if not html:
        return {}

    # Best-confidence first: structured schema.org data, then free text/tables.
    try:
        slots = _from_schema(html)
    except Exception:
        slots = {}
    if not slots:
        try:
            slots = _from_text(html)
        except Exception:
            slots = {}

    try:
        out = _format(slots)
    except Exception:
        return {}
    return {"hours": out} if out else {}

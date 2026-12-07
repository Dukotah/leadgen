"""
robots.txt courtesy for the one homepage fetch the audit makes per business.

allowed(url) answers "may our crawler fetch this URL?" using the site's
robots.txt, cached per host for the life of the process. It FAILS OPEN: a missing,
unreachable or unparseable robots.txt allows the fetch, because the overwhelming
majority of small-business sites publish none and we only ever request one page.
A site that explicitly disallows our user agent (or everyone) is honoured.

Set LEADGEN_IGNORE_ROBOTS=1 to bypass (for example when auditing your own sites).
"""

from __future__ import annotations

import os
import threading
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests

from .audit import hostname, user_agent

ROBOTS_TIMEOUT = 5
_lock = threading.Lock()
_cache: dict[str, RobotFileParser | None] = {}


def _agent_token(ua: str) -> str:
    """The product token robots.txt rules are matched against ('LeadGen/1.0 (+…)' -> 'LeadGen')."""
    return (ua or "").split("/", 1)[0].split(" ", 1)[0] or "*"


def _robots_url(url: str) -> str:
    u = url if "://" in url else "http://" + url
    parts = urlsplit(u)
    return urlunsplit((parts.scheme or "http", parts.netloc, "/robots.txt", "", ""))


def _load(host_key: str, robots_url: str) -> RobotFileParser | None:
    try:
        r = requests.get(robots_url, headers={"User-Agent": user_agent()}, timeout=ROBOTS_TIMEOUT)
    except Exception:
        return None
    if r.status_code != 200 or not r.text:
        return None
    rp = RobotFileParser()
    try:
        rp.parse(r.text.splitlines())
    except Exception:
        return None
    return rp


def allowed(url: str, ua: str | None = None) -> bool:
    """True unless the host's robots.txt explicitly disallows this URL for us."""
    ua = ua or user_agent()
    if not url or os.environ.get("LEADGEN_IGNORE_ROBOTS"):
        return True
    host = hostname(url)
    if not host:
        return True
    u = url if "://" in url else "http://" + url
    scheme = urlsplit(u).scheme or "http"
    key = f"{scheme}://{host}"
    with _lock:
        if key not in _cache:
            _cache[key] = _load(key, _robots_url(u))
        rp = _cache[key]
    if rp is None:
        return True
    try:
        return rp.can_fetch(_agent_token(ua), u)
    except Exception:
        return True


def clear_cache() -> None:
    with _lock:
        _cache.clear()

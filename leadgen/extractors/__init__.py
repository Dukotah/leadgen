"""
Auto-discovering extractor registry.

Each extractor is a single standalone module dropped into this package that
mines extra real facts out of a business's ALREADY-FETCHED homepage HTML and
writes them onto the lead record. The point is a richer, CRM-ready lead: owner,
socials, hours, services, reviews, photos and accessibility signals from a page
the pipeline already fetched, with no extra network calls.

ZERO shared-file edits to add an extractor
------------------------------------------
Drop a file here exposing two names and it is picked up automatically:

    NAME: str                       # short id, e.g. "socials"
    def extract(rec: dict, ctx: "ExtractCtx") -> dict: ...

`extract` returns a dict of new fields to merge onto the lead (return {} if it
found nothing). It MUST NOT fetch the network — the homepage is fetched once by
the dispatch and shared via ctx. A failing extractor never breaks the lead or
the other extractors (each runs inside try/except, matching the pipeline's soft
-error style).

Mirrors the spirit of the verticals/ registry: importing this package discovers
and imports every sibling module via pkgutil, and each module that defines the
hook is collected into REGISTRY.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ExtractCtx:
    """What every extractor receives alongside the record.

    Carries the homepage that the dispatch already fetched + parsed ONCE, so no
    extractor re-fetches:

      html:   the homepage HTML string (None if the site was unreachable / weak /
              absent). Most extractors read this.
      soup:   a parsed homepage object IF a parser is already available in the
              environment (BeautifulSoup), else None. The project parses with
              stdlib regex (see audit.py / signals.py), so DO NOT rely on soup —
              treat it as a best-effort convenience and fall back to `html`. No
              new HTML-parser dependency is added by the registry.
      url:    the final (post-redirect) homepage URL, or the record's website.
      audit:  the audit dict the audit step computed for this site (rec["audit"]),
              or {} — reachable/https/mobile_viewport/builder/load_ms/title/size_kb.
      rec:    the lead record itself (read-only by convention; write via the dict
              you RETURN from extract(), not by mutating rec).
      config: the per-run config blob (cfg) the pipeline threads through.
    """

    html: str | None = None
    soup: Any = None
    url: str = ""
    audit: dict = field(default_factory=dict)
    rec: dict = field(default_factory=dict)
    config: dict = field(default_factory=dict)


# (NAME, extract_fn) for every discovered extractor module.
REGISTRY: list[tuple[str, Callable[[dict, ExtractCtx], dict]]] = []


def _discover() -> None:
    """Import every sibling module and collect its hook into REGISTRY (idempotent)."""
    REGISTRY.clear()
    # Pick up any module file added since the package was first imported (tests
    # drop modules in at runtime; build tools may write .pyc lazily).
    importlib.invalidate_caches()
    for modinfo in pkgutil.iter_modules(__path__):
        name = modinfo.name
        if name.startswith("_"):
            continue
        full = f"{__name__}.{name}"
        try:
            if full in sys.modules:
                # Re-read from disk in case the file changed (re-discovery).
                mod = importlib.reload(sys.modules[full])
            else:
                mod = importlib.import_module(full)
        except Exception:
            # A broken extractor module must never break discovery of the others.
            continue
        hook = getattr(mod, "extract", None)
        label = getattr(mod, "NAME", name)
        if callable(hook):
            REGISTRY.append((str(label), hook))
    REGISTRY.sort(key=lambda t: t[0])


def registry() -> list[tuple[str, Callable[[dict, ExtractCtx], dict]]]:
    """The discovered extractors, discovering on first use. Re-discovers each call
    is avoided (cached after the first); call reload_extractors() to refresh."""
    if not REGISTRY:
        _discover()
    return list(REGISTRY)


def reload_extractors() -> list[tuple[str, Callable[[dict, ExtractCtx], dict]]]:
    """Force a re-scan of the package (useful in tests that add a module)."""
    _discover()
    return list(REGISTRY)


def _make_soup(html: str | None):
    """Best-effort BeautifulSoup parse IF bs4 is already installed; else None.
    Never adds a dependency and never raises."""
    if not html:
        return None
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return None
    try:
        return BeautifulSoup(html, "html.parser")
    except Exception:
        return None


def build_ctx(rec: dict, *, config: dict | None = None) -> ExtractCtx:
    """Assemble the ExtractCtx for one record from data already on it.

    Reads the homepage HTML the audit step stashed in rec["audit"]["html"] (so we
    DO NOT re-fetch), the audit dict, and the record's website as the URL. soup is
    only populated when a parser already exists in the environment.
    """
    rec = rec or {}
    audit = rec.get("audit") or {}
    html = audit.get("html") or None
    url = audit.get("final_url") or rec.get("website") or ""
    return ExtractCtx(
        html=html,
        soup=_make_soup(html),
        url=url,
        audit=audit,
        rec=rec,
        config=dict(config or {}),
    )


def run_extractors(
    rec: dict, ctx: ExtractCtx | None = None, *, config: dict | None = None, log=None
) -> dict:
    """Run every registered extractor over `rec` and merge their output onto it.

    Each extractor runs inside try/except so one failure never breaks the lead or
    the remaining extractors (the failure is logged via `log` if given and the
    extractor is skipped — matching the pipeline's soft-error style). Returns the
    same `rec` (mutated in place) for convenience.

    ctx: pass a prebuilt ExtractCtx to reuse an already-fetched/parsed homepage;
         when omitted one is built from rec (still no network — it reads the HTML
         the audit step already stored on the record).
    """
    if not isinstance(rec, dict):
        return rec
    if ctx is None:
        ctx = build_ctx(rec, config=config)
    for name, hook in registry():
        try:
            out = hook(rec, ctx)
        except Exception as e:  # noqa: BLE001 — soft error, keep going
            if log:
                biz = rec.get("name") or "(unnamed)"
                log(f"    extractor '{name}' failed for {biz}: {type(e).__name__}: {e}")
            continue
        if isinstance(out, dict):
            for k, v in out.items():
                # Don't clobber an existing non-empty value with an empty one.
                if v in (None, "") and rec.get(k) not in (None, ""):
                    continue
                rec[k] = v
    return rec

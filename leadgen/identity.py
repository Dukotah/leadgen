"""
Stable identity for a lead record, so the same business is the same row across
runs, sources and downstream systems (a CRM, a spreadsheet, another tool).

Two keys, both deterministic and network-free:

  id           The primary key a CRM should dedupe on. When the source hands us a
               durable identifier we use it verbatim, namespaced by source:
                 overture:<GERS id>   osm:node/123   npi:1234567890   foursquare:<fsq_place_id>
               Otherwise it falls back to "k:<normalized name>:<phone digits>".
  fingerprint  A 12-hex content hash of (normalized name, site host, phone digits,
               city). Survives re-runs even when a source re-issues ids, and lets
               two exports from different sources be joined when neither carried
               a durable id.

Both are written by stamp_identity() right after cross-source dedupe, so every
exported row carries them.
"""

from __future__ import annotations

import hashlib
import re

from .audit import hostname
from .quality import normalize_phone
from .suppression import norm


def _digits(s: str) -> str:
    """Phone digits in a canonical form: the E.164 digits when the number is a
    plausible US phone (so "(707) 555-0100" and "+1 707 555 0100" agree), else
    whatever digits were present."""
    raw = str(s or "")
    e164 = normalize_phone(raw)
    return re.sub(r"\D", "", e164 or raw)


def business_id(rec: dict) -> str:
    """Namespaced durable id when the source provided one, else a name+phone key."""
    rec = rec or {}
    source = str(rec.get("source") or "").strip().lower()
    source_id = str(rec.get("source_id") or "").strip()
    if source and source_id:
        return f"{source}:{source_id}"
    return f"k:{norm(rec.get('name', ''))}:{_digits(rec.get('phone', ''))}"


def fingerprint(rec: dict) -> str:
    """12-hex content hash of the fields that identify a business to a human."""
    rec = rec or {}
    parts = [
        norm(rec.get("name", "")),
        hostname(rec.get("website") or "").replace("www.", ""),
        _digits(rec.get("phone", "")),
        str(rec.get("city") or "").strip().lower(),
    ]
    digest = hashlib.sha1("|".join(parts).encode("utf-8", "replace"), usedforsecurity=False)
    return digest.hexdigest()[:12]


def stamp_identity(rec: dict) -> dict:
    """Write id + fingerprint onto the record (in place) and return it."""
    if not isinstance(rec, dict):
        return rec
    rec.setdefault("source_id", "")
    rec["id"] = business_id(rec)
    rec["fingerprint"] = fingerprint(rec)
    return rec

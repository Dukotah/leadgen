"""
The contact ledger: who you have already touched, and who you must never contact.

One small SQLite file in the Lead Engine folder that remembers every business a
run has exported (so a later run can skip them) and every email, phone or name
you have blocked (unsubscribed, bounced, complained, asked not to be called). A
lead matches when ANY of its identities matches: the stable id, the fingerprint,
the normalized name, an email or a phone. That catches an unsubscribed address
even when the business name differs from what was first scraped, which name-only
matching never could.

    seen      recorded automatically whenever a run is saved
    blocked   added by you (CSV, list of emails/phones, the CLI, the agent tool)

Blocked contacts are always dropped from results. Seen ones are dropped only when
a run asks (exclude_seen), so re-running a search for review still works.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .quality import normalize_phone
from .suppression import norm

BLOCK_REASONS = frozenset({"unsubscribed", "bounced", "complained", "do_not_call", "blocked"})
SEEN_REASON = "seen"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    kind    TEXT NOT NULL,       -- id | fingerprint | name | email | phone
    key     TEXT NOT NULL,
    reason  TEXT NOT NULL,       -- seen | unsubscribed | bounced | complained | do_not_call | blocked
    when_ts TEXT NOT NULL,
    note    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (kind, key, reason)
);
CREATE INDEX IF NOT EXISTS entries_key ON entries (kind, key);
"""

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def email_key(v: object) -> str:
    s = str(v or "").strip().lower()
    return s if _EMAIL_RE.match(s) else ""


def phone_key(v: object) -> str:
    raw = str(v or "")
    e164 = normalize_phone(raw)
    digits = re.sub(r"\D", "", e164 or raw)
    return digits if len(digits) >= 7 else ""


def name_key(v: object) -> str:
    k = norm(str(v or ""))
    return k if len(k) >= 3 else ""


def identities(rec: dict) -> list[tuple[str, str]]:
    """Every (kind, key) a record can be matched on."""
    low = {str(k).strip().lower().replace(" ", "_"): v for k, v in (rec or {}).items()}

    def get(*names: str) -> str:
        for n in names:
            v = low.get(n)
            if v not in (None, ""):
                return str(v)
        return ""

    out: list[tuple[str, str]] = []
    if get("id") and not str(get("id")).startswith("k:"):
        out.append(("id", str(get("id")).strip()))
    if get("fingerprint"):
        out.append(("fingerprint", str(get("fingerprint")).strip()))
    nk = name_key(get("name", "business", "business_name", "company", "company_name"))
    if nk:
        out.append(("name", nk))
    for col in ("email", "owner_email", "email_rejected", "all_emails", "other_emails"):
        for piece in re.split(r"[;,\s]+", get(col)):
            k = email_key(piece)
            if k:
                out.append(("email", k))
    for col in ("phone_e164", "phone", "phone_(e.164)", "owner_phone", "telephone", "mobile"):
        k = phone_key(get(col))
        if k:
            out.append(("phone", k))
    seen: set[tuple[str, str]] = set()
    unique = []
    for x in out:
        if x not in seen:
            seen.add(x)
            unique.append(x)
    return unique


class Ledger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        con = self._connect()
        try:
            con.executescript(_SCHEMA)
            con.commit()
        finally:
            con.close()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ── writing ──────────────────────────────────────────────────────────────
    def add(self, pairs: list[tuple[str, str]], reason: str, note: str = "") -> int:
        if not pairs:
            return 0
        when = self._now()
        con = self._connect()
        try:
            cur = con.executemany(
                "INSERT OR IGNORE INTO entries (kind, key, reason, when_ts, note) VALUES (?, ?, ?, ?, ?)",
                [(k, v, reason, when, note) for k, v in pairs],
            )
            con.commit()
            return cur.rowcount if cur.rowcount >= 0 else len(pairs)
        finally:
            con.close()

    def record_seen(self, rows: list[dict], note: str = "") -> int:
        """Remember every identity of every exported row."""
        pairs: list[tuple[str, str]] = []
        for r in rows or []:
            pairs.extend(identities(r))
        return self.add(pairs, SEEN_REASON, note)

    def block(
        self, *, emails=(), phones=(), names=(), reason: str = "blocked", note: str = ""
    ) -> int:
        if reason not in BLOCK_REASONS:
            raise ValueError(f"reason must be one of {', '.join(sorted(BLOCK_REASONS))}")
        pairs = [("email", k) for k in (email_key(e) for e in emails) if k]
        pairs += [("phone", k) for k in (phone_key(p) for p in phones) if k]
        pairs += [("name", k) for k in (name_key(n) for n in names) if k]
        return self.add(pairs, reason, note)

    def block_csv(
        self, path_or_text: str, *, is_text: bool = False, reason: str = "blocked"
    ) -> int:
        """Block every email, phone and name found in a CSV (any headers)."""
        text = (
            path_or_text
            if is_text
            else Path(path_or_text).read_text(encoding="utf-8-sig", errors="replace")
        )
        rows = list(csv.DictReader(io.StringIO(text)))
        pairs: list[tuple[str, str]] = []
        for r in rows:
            pairs.extend((k, v) for k, v in identities(r) if k in ("email", "phone", "name"))
        return self.add(pairs, reason, "csv")

    # ── reading ──────────────────────────────────────────────────────────────
    def reasons_for(self, rec: dict) -> list[str]:
        ids = identities(rec)
        if not ids:
            return []
        con = self._connect()
        try:
            found: set[str] = set()
            for kind, key in ids:
                for row in con.execute(
                    "SELECT reason FROM entries WHERE kind = ? AND key = ?", (kind, key)
                ):
                    found.add(row["reason"])
            return sorted(found)
        finally:
            con.close()

    def blocked(self, rec: dict) -> bool:
        return bool(set(self.reasons_for(rec)) & BLOCK_REASONS)

    def seen(self, rec: dict) -> bool:
        return SEEN_REASON in self.reasons_for(rec)

    def stats(self) -> dict:
        con = self._connect()
        try:
            out: dict = {"by_reason": {}, "by_kind": {}}
            for row in con.execute("SELECT reason, COUNT(*) n FROM entries GROUP BY reason"):
                out["by_reason"][row["reason"]] = row["n"]
            for row in con.execute("SELECT kind, COUNT(*) n FROM entries GROUP BY kind"):
                out["by_kind"][row["kind"]] = row["n"]
            out["blocked"] = sum(n for r, n in out["by_reason"].items() if r in BLOCK_REASONS)
            out["seen"] = out["by_reason"].get(SEEN_REASON, 0)
            return out
        finally:
            con.close()

    def clear(self, reason: str | None = None) -> int:
        con = self._connect()
        try:
            cur = (
                con.execute("DELETE FROM entries WHERE reason = ?", (reason,))
                if reason
                else con.execute("DELETE FROM entries")
            )
            con.commit()
            return cur.rowcount
        finally:
            con.close()

    def export_json(self) -> str:
        con = self._connect()
        try:
            rows = [
                dict(r)
                for r in con.execute(
                    "SELECT kind, key, reason, when_ts, note FROM entries ORDER BY when_ts"
                )
            ]
        finally:
            con.close()
        return json.dumps(rows, indent=2)

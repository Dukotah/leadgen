"""
Deliverability verification — decide, per email address, whether a message to it
will actually LAND (not hard-bounce). Bounces from a young sending domain hurt
reputation fast, so this is the last gate before a lead reaches your CRM.

It is deterministic and free (no paid verifier API):

  1. SYNTAX     — cheap regex reject of obviously-broken addresses.
  2. MX LOOKUP  — does the domain publish a mail exchanger? No MX and no A-record
                  fallback = the domain accepts no mail = guaranteed bounce.
  3. PROVIDER   — if the MX belongs to a major mailbox host (Google, Microsoft,
                  Yahoo, Zoho, Proton, Fastmail, Apple), the domain has real
                  mailboxes; those hosts return unreliable/hostile answers to a
                  cold RCPT probe, so we DON'T probe them — MX-present is enough.
  4. SMTP PROBE — for custom domains only, open one SMTP conversation to the MX and
                  RCPT TO the address. A hard 5xx reject on a NON-catch-all domain
                  is a real "undeliverable". To avoid false confidence, we first
                  RCPT a random address on the domain: if THAT is accepted too, the
                  domain is catch-all and RCPT tells us nothing -> "risky".

Verdicts (Verdict.status):
    deliverable   — MX at a known provider, OR RCPT accepted on a non-catch-all
    risky         — catch-all domain (accepts anything; can't confirm the mailbox)
    undeliverable — no MX at all, OR RCPT hard-rejected on a non-catch-all
    invalid       — fails basic syntax
    unknown       — probe blocked / greylisted / timed out / dnspython unavailable

Gate policy (keep_deliverable): DROP {invalid, undeliverable} — the definite
bounces — and KEEP {deliverable, risky, unknown} by default, because catch-all and
greylisting are normal for legitimate small-business mail and rarely bounce. Pass
strict=True to also drop unknown.

dnspython (a core dependency) does the MX lookups; if it is somehow missing, MX
resolution degrades to "unknown" (fail-open) so this module stays importable.

CLI:
    python -m leadgen.deliverability --csv in.csv --out clean.csv [--strict] \
        [--email-col email] [--smtp-probe]
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import smtplib
import socket
import time
from dataclasses import dataclass
from typing import Any

# ── lazy, guarded DNS ─────────────────────────────────────────────────────────
_dnsresolver: Any = None
_dnsexc: Any = None
try:  # dnspython is the only way to read MX in pure Python; degrade if absent.
    import dns.exception as _dnsexc
    import dns.resolver as _dnsresolver

    _HAVE_DNS = True
except Exception:  # pragma: no cover - exercised only where dnspython is absent
    _HAVE_DNS = False

# Deliberately loose: catch structurally-broken addresses, not RFC edge cases the
# real mail servers would accept anyway.
_EMAIL_RE = re.compile(r"^[^@\s]+@([^@\s.]+\.)+[a-zA-Z]{2,}$")

# Scrape artifact: page text like "call 800-6054 michael@x.com" collapses into
# "800-6054michael@x.com" — syntactically fine, MX resolves (the domain is a real
# business), and the mailbox does not exist. It hard-bounced in production
# (2026-09-01). A local part that STARTS with a phone-shaped digit run is that
# artifact; a trailing digit run ("john1975@") is a normal address and passes.
_ARTIFACT_LOCAL_RE = re.compile(r"^\d{3}[-.)]?\d{3,}\D")

# Consumer mailbox DOMAINS (the part after the @, not the MX): the provider runs
# the mailbox namespace itself, a cold RCPT probe is blocked or lies, and the
# infrastructure is unquestionably real — so these skip the probe and pass on MX.
# This is a statement about gmail.com the ADDRESS domain, never about a custom
# domain whose MX merely points at Google: a Workspace/M365/GoDaddy-hosted custom
# domain rejects unknown users, so "info@" there can be a hard bounce even though
# the MX is Google's. That conflation shipped 372 unprobed addresses as
# "deliverable" on 2026-08-31 and four of them bounced (12.5% breaker trip).
_CONSUMER_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "ymail.com",
        "rocketmail.com",
        "hotmail.com",
        "outlook.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "proton.me",
        "protonmail.com",
        "comcast.net",
        "gmx.com",
        "gmx.net",
        "mail.com",
    }
)

# Legacy freemail (mostly telco hand-me-downs): the provider still runs the MX,
# accepts RCPT for everything, and a huge share of the mailboxes are abandoned —
# the observed 8/31–9/1 bounces included dead aol.com and att.net boxes that no
# free check can catch. Risky, never auto-verified deliverable: cold pipelines
# should treat these as not worth a bounce.
_LEGACY_FREEMAIL = frozenset(
    {
        "aol.com",
        "att.net",
        "sbcglobal.net",
        "pacbell.net",
        "bellsouth.net",
        "ameritech.net",
        "swbell.net",
        "snet.net",
        "prodigy.net",
        "verizon.net",
        "currently.com",
        "windstream.net",
        "roadrunner.com",
        "rr.com",
        "earthlink.net",
        "juno.com",
        "netzero.net",
    }
)

# MAIL FROM / HELO for the optional SMTP probe. They must name a real domain YOU
# control (servers that check the return path reject the conversation otherwise),
# so there is no default: the probe stays off until both are set.
_PROBE_FROM = os.environ.get("LEADGEN_SMTP_FROM", "")
_PROBE_HELO = os.environ.get("LEADGEN_SMTP_HELO", "")

_KEEP_DEFAULT = {"deliverable", "risky", "unknown"}
_KEEP_STRICT = {"deliverable", "risky"}

# Re-verify anything whose last verification is older than this before its first
# send: a domain that verified clean 90+ days ago may have lapsed (mailbox closed,
# domain expired), and a stale "deliverable" is a bounce waiting to happen.
REVERIFY_AFTER_DAYS = 90
_REVERIFY_AFTER_SECONDS = REVERIFY_AFTER_DAYS * 86400


@dataclass
class Verdict:
    email: str
    status: str  # deliverable | risky | undeliverable | invalid | unknown
    reason: str = ""
    mx: str = ""
    catch_all: bool = False
    # Provenance so a caller can tell an SMTP-confirmed mailbox from an MX-only
    # guess, route risky verdicts to their own lane, and re-verify stale ones.
    source: str = "mx"  # mx | mx-only | smtp
    verified_at: float = 0.0  # epoch seconds of THIS verification (0 = now-ish)

    def __post_init__(self) -> None:
        if not self.verified_at:
            self.verified_at = time.time()

    def keep(self, *, strict: bool = False) -> bool:
        keepers = _KEEP_STRICT if strict else _KEEP_DEFAULT
        return self.status in keepers

    @property
    def unverified(self) -> bool:
        """True when no mailbox-level check ran (MX evidence only). Honest but weak;
        labelled for the audit trail."""
        return self.source in ("mx", "mx-only")

    @property
    def throttled_lane(self) -> bool:
        """risky verdicts (catch-all / accept-all / legacy freemail / low-confidence)
        go to a SEPARATE throttled lane that never trips the deliverability breaker:
        they are send-eligible but at a slow drip, isolated from the main pool."""
        return self.status == "risky"

    def is_stale(self, *, now: float | None = None) -> bool:
        """Older than REVERIFY_AFTER_DAYS -> must be re-verified before a first send."""
        now = time.time() if now is None else now
        return (now - (self.verified_at or 0)) > _REVERIFY_AFTER_SECONDS


def needs_reverify(verified_at, *, now: float | None = None) -> bool:
    """True if a stored verification timestamp is missing or older than the 90-day
    window. `verified_at` may be epoch seconds (int/float), an ISO-8601 string, or
    empty/None (never verified -> always re-verify). Never raises."""
    if not verified_at:
        return True
    ts = 0.0
    if isinstance(verified_at, (int, float)):
        ts = float(verified_at)
    else:
        s = str(verified_at).strip()
        try:
            ts = float(s)  # bare epoch seconds
        except ValueError:
            try:
                from datetime import datetime

                ts = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            except Exception:
                return True  # unparseable -> treat as never verified
    now = time.time() if now is None else now
    return (now - ts) > _REVERIFY_AFTER_SECONDS


# ── per-run caches (MX + catch-all are per-domain, not per-address) ────────────
_mx_cache: dict[str, list[str]] = {}
_catchall_cache: dict[str, bool] = {}


def _domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].strip().lower()


# Public resolvers to fall back to when the system resolver times out. A batch
# run makes hundreds of queries in a burst and consumer ISP resolvers rate-limit
# under that load — without a retry the timeouts land as "unknown" and quietly
# hold back perfectly good leads (observed: Google Workspace domains reported as
# "mx lookup failed" that resolve fine on a second try).
_FALLBACK_NAMESERVERS = (["8.8.8.8", "8.8.4.4"], ["1.1.1.1", "1.0.0.1"])


def mx_hosts(domain: str, timeout: float = 5.0) -> list[str] | None:
    """MX hostnames for a domain, best (lowest-preference) first. Returns [] when
    the domain resolves but publishes no MX (A-record fallback handled by caller),
    None when resolution itself failed/was unavailable (-> unknown).

    A timeout is retried against public resolvers before giving up, because a
    false "unknown" costs a real lead."""
    if domain in _mx_cache:
        return _mx_cache[domain]
    if not _HAVE_DNS:
        return None

    attempts: list[list[str] | None] = [None]  # None = the system resolver
    attempts.extend(list(ns) for ns in _FALLBACK_NAMESERVERS)

    for nameservers in attempts:
        try:
            resolver = _dnsresolver.Resolver()
            if nameservers:
                resolver.nameservers = nameservers
            resolver.lifetime = timeout
            resolver.timeout = timeout
            answers = resolver.resolve(domain, "MX")
            hosts = [
                str(r.exchange).rstrip(".").lower()
                for r in sorted(answers, key=lambda r: r.preference)
            ]
            _mx_cache[domain] = hosts
            return hosts
        except (_dnsresolver.NXDOMAIN, _dnsresolver.NoAnswer):
            # Domain exists but no MX -> try implicit A/AAAA fallback per RFC 5321.
            try:
                socket.getaddrinfo(domain, 25)
                _mx_cache[domain] = [domain]  # the domain itself is the mail host
                return [domain]
            except OSError:
                _mx_cache[domain] = []
                return []
        except (_dnsexc.Timeout, _dnsresolver.NoNameservers, OSError):
            continue  # transient — try the next resolver
        except Exception:  # pragma: no cover - defensive: never raise to the caller
            return None
    return None


# A 5xx at RCPT does NOT always mean "this mailbox does not exist". Many servers
# reject the *probe itself* — because the probing IP is on a residential blocklist
# (Spamhaus PBL covers every home connection), because they demand authentication,
# or because they refuse to relay for an unknown sender. Those rejects say nothing
# about the recipient, and scoring them as undeliverable silently throws away good
# leads. Only a recipient-specific reject is real evidence of a dead mailbox.
_MAILBOX_REJECT = re.compile(
    r"5\.1\.[01]|user unknown|unknown user|no such user|no such recipient|"
    r"recipient (?:address )?(?:rejected|unknown|not found)|mailbox (?:unavailable|not found|"
    r"does not exist)|address (?:unknown|rejected)|invalid recipient|"
    r"does not exist|not our customer",
    re.I,
)
_POLICY_REJECT = re.compile(
    r"spamhaus|blocklist|blacklist|blocked|dnsbl|rbl\b|pbl\b|sbl\b|"
    r"authentication required|auth required|not authenticated|relay(?:ing)? (?:denied|"
    r"not permitted|access denied)|access denied|policy|reputation|greylist|"
    r"rate limit|too many|try again|temporarily (?:deferred|rejected)|client host rejected",
    re.I,
)


def _classify_rcpt(code: int, text: str) -> str:
    """Turn an RCPT reply into evidence about the RECIPIENT: 'accept', 'mailbox'
    (a real dead-mailbox reject), or 'policy' (the server refused us, not them)."""
    if 200 <= code < 300:
        return "accept"
    if 400 <= code < 500:
        return "policy"  # greylist / temp defer — tells us nothing
    if _MAILBOX_REJECT.search(text) and not _POLICY_REJECT.search(text):
        return "mailbox"
    if _POLICY_REJECT.search(text):
        return "policy"
    # Unlabelled 5xx: 550 is conventionally "mailbox unavailable", the rest are
    # more often sender-side policy. Stay conservative — never invent a bounce.
    return "mailbox" if code == 550 else "policy"


def _smtp_rcpt(mx: str, address: str, timeout: float) -> tuple[int, str] | None:
    """Open an SMTP conversation to `mx` and RCPT TO `address`. Returns the SMTP
    (code, message) or None if the conversation could not be completed
    (blocked/timeout) -> caller treats as unknown."""
    try:
        with smtplib.SMTP(mx, 25, timeout=timeout) as smtp:
            smtp.ehlo_or_helo_if_needed()
            smtp.helo(_PROBE_HELO)
            smtp.mail(_PROBE_FROM)
            code, msg = smtp.rcpt(address)
            text = msg.decode("utf-8", "replace") if isinstance(msg, bytes) else str(msg)
            return code, text
    except (
        TimeoutError,
        smtplib.SMTPServerDisconnected,
        smtplib.SMTPConnectError,
        smtplib.SMTPHeloError,
        ConnectionError,
        OSError,
    ):
        return None
    except smtplib.SMTPException:
        return None


def _is_catch_all(domain: str, mx: str, timeout: float) -> bool | None:
    """Does the domain accept mail for a definitely-nonexistent address? True =>
    catch-all (RCPT results are meaningless). None => couldn't tell."""
    if domain in _catchall_cache:
        return _catchall_cache[domain]
    probe = f"no-such-mailbox-8x7q2v9z1k@{domain}"
    reply = _smtp_rcpt(mx, probe, timeout)
    if reply is None:
        return None
    kind = _classify_rcpt(*reply)
    if kind == "policy":
        return None  # the server refused US — it never judged the address
    catch = kind == "accept"
    _catchall_cache[domain] = catch
    return catch


def smtp_probe_configured() -> bool:
    """The RCPT probe needs a real HELO domain and MAIL FROM we control; without
    them many servers reject the conversation itself and we would misreport.
    Set LEADGEN_SMTP_HELO and LEADGEN_SMTP_FROM to enable it."""
    return bool(_PROBE_FROM and _PROBE_HELO)


def verify_email(email: str, *, do_smtp: bool = False, timeout: float = 6.0) -> Verdict:
    """Full deliverability verdict for one address. Network-bounded by `timeout`;
    never raises. No API keys, no paid services.

    Order of evidence:
      1. cheap offline rejects (syntax, phone-scrape artifact, legacy freemail),
      2. MX lookup (no mail exchanger = guaranteed bounce),
      3. consumer mailbox domains pass on MX alone (the provider is real and
         refuses probes),
      4. for custom domains, EITHER the SMTP RCPT probe (do_smtp=True, needs port
         25 and LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM) OR an MX-only verdict that
         is honestly labelled "unknown" with source "mx-only".
    """
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        return Verdict(email, "invalid", "bad syntax")
    if _ARTIFACT_LOCAL_RE.match(email.split("@", 1)[0]):
        return Verdict(email, "invalid", "local part looks like a phone-number scrape artifact")

    domain = _domain(email)
    # Legacy freemail: MX resolves, RCPT accepts everything, and abandonment is
    # rampant — no free signal distinguishes a live box from a dead one. Risky
    # before any network work so every caller sorts these out of cold sends.
    if domain in _LEGACY_FREEMAIL:
        return Verdict(email, "risky", "legacy freemail; high abandonment, unverifiable")

    hosts = mx_hosts(domain, timeout=timeout)
    if hosts is None:
        return Verdict(email, "unknown", "mx lookup unavailable/failed")
    if not hosts:
        return Verdict(email, "undeliverable", "no MX / domain accepts no mail")

    mx = hosts[0]
    # Consumer mailbox domain: the provider runs the namespace, probes are
    # blocked or meaningless, and the infrastructure is real. Custom domains
    # get NO such pass — a Workspace/M365-hosted custom domain rejects unknown
    # users, so they go through the probe like any other custom domain.
    if domain in _CONSUMER_DOMAINS:
        return Verdict(email, "deliverable", "consumer mailbox provider", mx=mx)
    if do_smtp and not smtp_probe_configured():
        do_smtp = False
    if not do_smtp:
        # MX-only: the domain publishes mail infrastructure but no mailbox-level
        # check ran (port 25 is blocked on most networks). Honest but WEAK, so it is
        # labelled unknown rather than sold as deliverable — the caller keeps it
        # (unknown is not a bounce class) and the source records what was checked.
        return Verdict(email, "unknown", "mx present; mailbox not probed", mx=mx, source="mx-only")

    # Custom domain: is it catch-all? If so RCPT can't confirm the mailbox.
    catch = _is_catch_all(domain, mx, timeout)
    if catch:
        return Verdict(email, "risky", "catch-all domain", mx=mx, catch_all=True, source="smtp")

    reply = _smtp_rcpt(mx, email, timeout)
    if reply is None:
        return Verdict(email, "unknown", "probe blocked/timeout", mx=mx)
    code, text = reply
    kind = _classify_rcpt(code, text)
    if kind == "accept":
        return Verdict(email, "deliverable", f"rcpt {code}", mx=mx, source="smtp")
    if kind == "mailbox":
        return Verdict(email, "undeliverable", f"rcpt {code}: {text[:80]}", mx=mx, source="smtp")
    # The server rejected the probe on its own policy (blocklisted probe IP, auth
    # required, greylist). It never told us anything about this mailbox.
    return Verdict(email, "unknown", f"probe refused (rcpt {code}: {text[:80]})", mx=mx)


# ── CLI: filter a CSV down to deliverable leads ───────────────────────────────
def _run_csv(
    in_path: str,
    out_path: str,
    *,
    email_col: str,
    strict: bool,
    do_smtp: bool,
    deliverable_only: bool = False,
) -> int:
    with open(in_path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
        fieldnames = rows[0].keys() if rows else []
    kept: list[dict] = []
    tally: dict[str, int] = {}
    for row in rows:
        v = verify_email(row.get(email_col, ""), do_smtp=do_smtp)
        tally[v.status] = tally.get(v.status, 0) + 1
        row["deliverability"] = v.status
        row["deliverability_reason"] = v.reason
        keep = (v.status == "deliverable") if deliverable_only else v.keep(strict=strict)
        if keep:
            kept.append(row)
    out_cols = list(fieldnames) + ["deliverability", "deliverability_reason"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=out_cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(kept)
    summary = " ".join(f"{k}={v}" for k, v in sorted(tally.items()))
    print(f"[deliverability] {len(rows)} in -> {len(kept)} kept (strict={strict}) | {summary}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="leadgen.deliverability", description="Drop bounce-prone emails from a CSV."
    )
    ap.add_argument("--csv", required=True, help="input CSV with an email column")
    ap.add_argument("--out", required=True, help="filtered CSV to write")
    ap.add_argument("--email-col", default="email")
    ap.add_argument(
        "--strict", action="store_true", help="also drop 'unknown' (probe-blocked/greylisted)"
    )
    ap.add_argument(
        "--smtp-probe",
        action="store_true",
        help="also RCPT-probe custom domains over SMTP (needs outbound port 25 "
        "and LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM)",
    )
    ap.add_argument(
        "--deliverable-only",
        action="store_true",
        help="keep ONLY positively-confirmed mailboxes (drops catch-all "
        "and probe-blocked too) — the bar for autonomous cold sends",
    )
    args = ap.parse_args(argv)
    return _run_csv(
        args.csv,
        args.out,
        email_col=args.email_col,
        strict=args.strict,
        do_smtp=args.smtp_probe,
        deliverable_only=args.deliverable_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())

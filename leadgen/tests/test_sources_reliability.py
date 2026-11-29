"""
Reliability tests for leadgen.sources (P11):

  1. _get_json_retry: succeeds first try, retries transient HTTP/connection
     failures with backoff, gives up on non-retryable status, and never raises.
  2. Socrata / NPI / ArcGIS collectors recover when the FIRST network call is a
     transient hiccup (a retryable status or a RequestException) and succeed on a
     later attempt — proving the retry is wired into each source.
  3. Overture release detection: validate-the-fallback behavior. When detection
     fails AND the pinned fallback is gone, we surface a RuntimeError instead of
     silently streaming a dead release; when the fallback validates, we use it.

All offline: requests.get/post are monkeypatched and time.sleep is stubbed so
the backoff never actually waits. Originals are restored in `finally`.

Run:  python -m pytest -q leadgen/tests/test_sources_reliability.py
  or:  python leadgen/tests/test_sources_reliability.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import requests

from leadgen import sources as S

# ── fakes ─────────────────────────────────────────────────────────────────────


class FakeResponse:
    def __init__(self, *, json_data=None, status_code=200, raise_value_error=False):
        self.status_code = status_code
        self._json = json_data
        self._raise = raise_value_error

    def json(self):
        if self._raise:
            raise ValueError("no JSON body")
        return self._json


class _Seq:
    """Callable returning canned items (FakeResponse or an Exception to raise) in
    order; the last item repeats once exhausted. Records call count."""

    def __init__(self, items):
        self.items = list(items)
        self.n = 0

    def __call__(self, url, *a, **k):
        item = self.items[min(self.n, len(self.items) - 1)]
        self.n += 1
        if isinstance(item, BaseException):
            raise item
        return item


def _no_sleep(_seconds):  # injected so retries don't actually wait
    return None


def _silent(*_a, **_k):
    return None


# ── _get_json_retry ───────────────────────────────────────────────────────────


def test_retry_success_first_try_no_sleep():
    seq = _Seq([FakeResponse(json_data={"ok": 1})])
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out == {"ok": 1}
    assert seq.n == 1  # no retry needed


def test_retry_recovers_from_transient_status():
    # 503 then 200 -> should retry once and return the good body.
    seq = _Seq([FakeResponse(status_code=503), FakeResponse(json_data={"ok": "recovered"})])
    sleeps = []
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=sleeps.append)
    finally:
        S.requests.get = orig
    assert out == {"ok": "recovered"}
    assert seq.n == 2
    assert len(sleeps) == 1 and sleeps[0] > 0  # backed off once


def test_retry_recovers_from_connection_error():
    seq = _Seq([requests.exceptions.ConnectionError("boom"), FakeResponse(json_data={"ok": 2})])
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out == {"ok": 2}
    assert seq.n == 2


def test_retry_gives_up_after_attempts():
    seq = _Seq([FakeResponse(status_code=503)])  # always 503
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out is None
    assert seq.n == S.RETRY_ATTEMPTS  # exhausted all attempts


def test_retry_no_retry_on_non_retryable_status():
    seq = _Seq([FakeResponse(status_code=404)])
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out is None
    assert seq.n == 1  # 404 is not retried


def test_retry_bad_json_returns_none_no_retry():
    seq = _Seq([FakeResponse(raise_value_error=True)])
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out is None
    assert seq.n == 1


def test_retry_never_raises_to_caller():
    # Even a persistent RequestException must come back as None, never propagate.
    seq = _Seq([requests.exceptions.Timeout("t")])
    orig = S.requests.get
    try:
        S.requests.get = seq
        out = S._get_json_retry("http://x", log=_silent, sleep=_no_sleep)
    finally:
        S.requests.get = orig
    assert out is None
    assert seq.n == S.RETRY_ATTEMPTS


# ── collectors wired through the retry ────────────────────────────────────────


def test_socrata_recovers_from_transient_then_reads(monkeypatch):
    monkeypatch.setattr(S.time, "sleep", _no_sleep)
    # catalog: 503 then good; dataset: ConnectionError then good rows.
    catalog_ok = FakeResponse(
        json_data={
            "results": [
                {
                    "metadata": {"domain": "data.austintexas.gov"},
                    "resource": {"id": "abcd-1234", "name": "Austin Business Licenses"},
                },
            ]
        }
    )
    dataset_ok = FakeResponse(
        json_data=[
            {"business_name": "Joe's Tacos", "city": "Austin", "state": "TX"},
        ]
    )
    seq = _Seq(
        [
            FakeResponse(status_code=503),
            catalog_ok,
            requests.exceptions.ConnectionError("x"),
            dataset_ok,
        ]
    )
    orig = S.requests.get
    try:
        S.requests.get = seq
        recs = S.socrata_collect("Austin, Texas", log=_silent)
    finally:
        S.requests.get = orig
    assert len(recs) == 1
    assert recs[0]["name"] == "Joe's Tacos"
    assert recs[0]["source"] == "socrata"


def test_npi_recovers_from_transient(monkeypatch):
    monkeypatch.setattr(S.time, "sleep", _no_sleep)
    page = FakeResponse(
        json_data={
            "results": [
                {
                    "number": "1234567890",
                    "basic": {"organization_name": "Cedar Dental Group"},
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "12 Oak St",
                            "city": "AUSTIN",
                            "state": "TX",
                            "postal_code": "78701",
                            "telephone_number": "512-555-0100",
                        }
                    ],
                    "taxonomies": [{"desc": "Dentist", "primary": True}],
                },
            ]
        }
    )
    # first NPI call is a 502, then a good page (which stops paging: len < 200).
    seq = _Seq([FakeResponse(status_code=502), page])
    orig = S.requests.get
    try:
        S.requests.get = seq
        recs = S.npi_collect("Austin, Texas", limit=10, log=_silent)
    finally:
        S.requests.get = orig
    assert len(recs) == 1
    assert recs[0]["name"] == "Cedar Dental Group"
    assert recs[0]["source"] == "npi"


def test_npi_transient_failure_does_not_raise(monkeypatch):
    monkeypatch.setattr(S.time, "sleep", _no_sleep)
    # Persistent 503 across all retries -> source yields nothing, no exception.
    seq = _Seq([FakeResponse(status_code=503)])
    orig = S.requests.get
    try:
        S.requests.get = seq
        recs = S.npi_collect("Austin, Texas", limit=10, log=_silent)
    finally:
        S.requests.get = orig
    assert recs == []


def test_arcgis_recovers_from_transient(monkeypatch):
    monkeypatch.setattr(S.time, "sleep", _no_sleep)
    feats = FakeResponse(
        json_data={
            "features": [
                {
                    "attributes": {
                        "business_name": "Lakeside Cafe",
                        "city": "Boulder",
                        "state": "CO",
                        "zip": "80301",
                        "phone": "3035550100",
                    }
                },
            ]
        }
    )
    seq = _Seq([requests.exceptions.ConnectionError("x"), feats])
    orig = S.requests.get
    try:
        S.requests.get = seq
        recs = S.arcgis_collect(
            "Boulder, Colorado",
            log=_silent,
            layers=["https://maps.example.gov/arcgis/rest/services/Lic/FeatureServer/0"],
        )
    finally:
        S.requests.get = orig
    assert len(recs) == 1
    assert recs[0]["name"] == "Lakeside Cafe"
    assert recs[0]["source"] == "arcgis"


# ── Overture release validation ───────────────────────────────────────────────


class _FakeCon:
    """Minimal DuckDB connection stand-in. `glob_hits` maps a substring of the
    SQL to the rows returned; anything else returns []. `detect_raises` makes the
    detection query raise to exercise the warn-and-fallback path."""

    def __init__(self, *, detect_rows=None, fallback_exists=False, detect_raises=False):
        self.detect_rows = detect_rows
        self.fallback_exists = fallback_exists
        self.detect_raises = detect_raises

    def execute(self, sql, *params):
        self._last = sql
        return self

    def fetchall(self):
        sql = self._last
        # the validation probe is a "SELECT 1 FROM glob(... <FALLBACK> ...)"
        if "SELECT 1 FROM glob" in sql:
            return [(1,)] if self.fallback_exists else []
        # otherwise it's the detection query
        if self.detect_raises:
            raise RuntimeError("s3 down")
        return self.detect_rows or []


def test_overture_release_uses_detected():
    con = _FakeCon(detect_rows=[("2026-06-01.0",)])
    assert S._overture_release(con, log=_silent) == "2026-06-01.0"


def test_overture_release_validated_fallback():
    # detection finds nothing, but the pinned fallback validates -> use it.
    msgs = []
    con = _FakeCon(detect_rows=[], fallback_exists=True)
    rel = S._overture_release(con, log=msgs.append)
    assert rel == S.FALLBACK_RELEASE
    joined = " ".join(msgs).lower()
    assert "warning" in joined  # surfaced, not silent


def test_overture_release_raises_when_fallback_dead():
    # detection finds nothing AND the fallback isn't readable -> loud failure.
    con = _FakeCon(detect_rows=[], fallback_exists=False)
    raised = False
    try:
        S._overture_release(con, log=_silent)
    except RuntimeError as e:
        raised = True
        assert "FALLBACK_RELEASE" in str(e)
    assert raised, "expected a RuntimeError surfacing the dead-release condition"


def test_overture_release_warns_on_detection_exception():
    # detection raises, fallback validates -> warn + use fallback (no crash).
    msgs = []
    con = _FakeCon(detect_raises=True, fallback_exists=True)
    rel = S._overture_release(con, log=msgs.append)
    assert rel == S.FALLBACK_RELEASE
    assert any("detection failed" in m.lower() for m in msgs)


# ── standalone runner (mirrors the repo's other test files) ───────────────────


def _run_all():
    import types

    fns = [
        g
        for n, g in sorted(globals().items())
        if n.startswith("test_") and isinstance(g, types.FunctionType)
    ]

    class _MP:
        """Tiny monkeypatch shim so the runner works without pytest."""

        def __init__(self):
            self._undo = []

        def setattr(self, obj, name, value):
            self._undo.append((obj, name, getattr(obj, name)))
            setattr(obj, name, value)

        def undo(self):
            for obj, name, val in reversed(self._undo):
                setattr(obj, name, val)
            self._undo.clear()

    failed = 0
    for fn in fns:
        mp = _MP()
        try:
            if fn.__code__.co_argcount:
                fn(mp)
            else:
                fn()
            print(f"  PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
        finally:
            mp.undo()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    return failed


if __name__ == "__main__":
    raise SystemExit(_run_all())

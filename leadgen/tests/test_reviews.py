"""
Offline tests for the reviews extractor (P7).

Covers:
  * schema.org JSON-LD AggregateRating (rating + count) and Review (quotes),
    including the nested "aggregateRating" key on a LocalBusiness node and an
    @graph wrapper
  * schema.org microdata (itemprop) rating/count fallback
  * visible-copy rating ("4.8 out of 5", "rated 4.9 stars") and count
    ("(127 reviews)", "Based on 1,024 reviews")
  * visible <blockquote> / .testimonial quotes with trailing attribution stripped
  * Google/Yelp/BBB link present but no numbers -> nothing invented (blank)
  * the absent case returns {}
  * dispatch through the auto-discovering registry (build_ctx / run_extractors)

All offline — no network is touched.
Run:  python -m pytest -q leadgen/tests/test_reviews.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import build_ctx, reload_extractors, run_extractors
from leadgen.extractors.reviews import NAME, extract


class _Ctx:
    """Minimal stand-in for ExtractCtx for direct extract() unit tests."""

    def __init__(self, html, url="http://acme.example"):
        self.html = html
        self.url = url
        self.soup = None
        self.audit = {}
        self.rec = {}
        self.config = {}


# ── fixtures ───────────────────────────────────────────────────────────────────

JSONLD_AGG = """
<html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "LocalBusiness",
  "name": "Bright Smile Dental",
  "aggregateRating": {
    "@type": "AggregateRating",
    "ratingValue": "4.8",
    "reviewCount": "127"
  },
  "review": [
    {"@type": "Review", "reviewBody": "Best dental visit I have ever had, truly painless."},
    {"@type": "Review", "reviewBody": "Friendly staff and they got me in same day."}
  ]
}
</script>
</head><body><h1>Bright Smile Dental</h1></body></html>
"""

JSONLD_GRAPH = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@graph":[
  {"@type":"WebSite","name":"Acme"},
  {"@type":"AggregateRating","ratingValue":5,"ratingCount":"42"}
]}
</script>
</head><body></body></html>
"""

MICRODATA = """
<html><body>
<div itemscope itemtype="https://schema.org/AggregateRating">
  <span itemprop="ratingValue">4.6</span> stars from
  <span itemprop="reviewCount">88</span> reviews
</div>
</body></html>
"""

VISIBLE_QUOTES = """
<html><body>
<section class="reviews">
  <p>We are rated 4.9 out of 5 by our customers.</p>
  <p>Based on 1,024 reviews on Google.</p>
  <blockquote>"They saved us thousands on our remodel!" — Jane D., Petaluma</blockquote>
  <div class="testimonial">"Punctual, tidy, and fair pricing every time." - Mark L.</div>
  <a href="https://www.yelp.com/biz/acme-plumbing">See us on Yelp</a>
</section>
</body></html>
"""

VISIBLE_RATING_STARS = """
<html><body><p>Customers have rated us 4.7 stars across 312 ratings.</p></body></html>
"""

LINK_ONLY = """
<html><body>
<p>Find us on review sites:</p>
<a href="https://www.google.com/maps/place/Acme">Google</a>
<a href="https://www.bbb.org/us/ca/acme">BBB</a>
<a href="https://www.yelp.com/biz/acme">Yelp</a>
</body></html>
"""

NO_REVIEWS = """
<html><head><title>Acme Plumbing</title></head>
<body><h1>Acme Plumbing</h1><p>Call us today for a free estimate.</p></body></html>
"""


# ── JSON-LD ─────────────────────────────────────────────────────────────────────


def test_jsonld_aggregate_rating_and_reviews():
    out = extract({}, _Ctx(JSONLD_AGG))
    assert out["reviews_rating"] == "4.8"
    assert out["reviews_count"] == "127"
    quotes = out["reviews_quotes"].split("|")
    assert len(quotes) == 2
    assert "Best dental visit" in quotes[0]
    # Attribution-free body quotes pass straight through.
    assert "same day" in quotes[1]


def test_jsonld_graph_and_rating_count_alias():
    out = extract({}, _Ctx(JSONLD_GRAPH))
    assert out["reviews_rating"] == "5"  # 5.0 -> "5"
    assert out["reviews_count"] == "42"  # ratingCount alias
    assert "reviews_quotes" not in out


# ── microdata ───────────────────────────────────────────────────────────────────


def test_microdata_fallback():
    out = extract({}, _Ctx(MICRODATA))
    assert out["reviews_rating"] == "4.6"
    assert out["reviews_count"] == "88"


# ── visible copy ────────────────────────────────────────────────────────────────


def test_visible_rating_count_and_quotes():
    out = extract({}, _Ctx(VISIBLE_QUOTES))
    assert out["reviews_rating"] == "4.9"
    assert out["reviews_count"] == "1024"  # comma stripped
    quotes = out["reviews_quotes"].split("|")
    assert len(quotes) == 2
    # Trailing "— Jane D., Petaluma" attribution stripped.
    assert quotes[0] == "They saved us thousands on our remodel!"
    assert quotes[1] == "Punctual, tidy, and fair pricing every time."


def test_visible_rated_stars():
    out = extract({}, _Ctx(VISIBLE_RATING_STARS))
    assert out["reviews_rating"] == "4.7"
    assert out["reviews_count"] == "312"


# ── negative cases ──────────────────────────────────────────────────────────────


def test_link_only_invents_nothing():
    out = extract({}, _Ctx(LINK_ONLY))
    assert "reviews_rating" not in out
    assert "reviews_count" not in out
    assert "reviews_quotes" not in out


def test_no_reviews_returns_empty():
    assert extract({}, _Ctx(NO_REVIEWS)) == {}


def test_none_html_returns_empty():
    assert extract({}, _Ctx(None)) == {}


def test_malformed_jsonld_does_not_raise():
    html = '<script type="application/ld+json">{ broken json ,,, }</script>'
    assert extract({}, _Ctx(html)) == {}


# ── dispatch through the registry ───────────────────────────────────────────────


def test_registered_and_dispatches():
    reg = reload_extractors()
    assert NAME in [n for n, _ in reg]

    rec = {
        "name": "Bright Smile Dental",
        "audit": {"html": JSONLD_AGG, "final_url": "https://bright.example", "reachable": True},
    }
    run_extractors(rec, build_ctx(rec))
    assert rec["reviews_rating"] == "4.8"
    assert rec["reviews_count"] == "127"
    assert "Best dental visit" in rec["reviews_quotes"]


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main(["-q", __file__]))

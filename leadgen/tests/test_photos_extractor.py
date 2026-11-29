"""
Offline tests for the photos extractor (P5).

Feeds fixture HTML with a deliberate mix of logos/icons/sprites/tracking pixels
AND real content photos through extract(), and asserts:
  * logos / icons / sprites / tracking pixels / social badges are excluded
  * real hero + gallery photos are kept, absolutized against the page URL
  * og:image is captured and ranked first
  * tiny declared-dimension images are dropped
  * the result is a pipe-joined photo_urls string, <= 5 URLs
  * no network is touched (reads ctx.html only)
  * the module is discoverable + dispatchable via the registry

Run:  python -m pytest -q leadgen/tests/test_photos_extractor.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from leadgen.extractors import ExtractCtx, build_ctx, reload_extractors, run_extractors
from leadgen.extractors import photos as photos_mod

# A realistic homepage: logo + favicon-ish icon + sprite + 1x1 tracking pixel +
# social badges + a payment logo + a tiny declared-size thumb, mixed in with a
# real og:image, a hero, two gallery photos, and a CSS background hero.
PAGE = """
<html><head>
  <title>Harborview Cafe</title>
  <meta property="og:image" content="https://harborview.example/img/og-cover.jpg">
  <link rel="icon" href="/favicon.ico">
  <style>
    .hero { background-image: url('/img/hero-bg.jpg'); }
    .grad { background: linear-gradient(#fff, #000); }
  </style>
</head>
<body>
  <header>
    <img src="/img/logo.png" alt="Harborview Cafe logo">
    <img src="/assets/sprite.png" alt="">
  </header>
  <section class="hero">
    <img src="https://harborview.example/img/storefront-hero.jpg" alt="Our storefront" width="1600" height="900">
  </section>
  <section class="gallery">
    <img data-src="/photos/interior-1.jpg" alt="Cozy interior" class="gallery-item">
    <img srcset="/photos/latte-art-480.jpg 480w, /photos/latte-art-1200.jpg 1200w" alt="Latte art">
    <img src="/icons/arrow-right.svg" alt="next">
    <img src="/img/team-thumb.jpg" alt="staff" width="80" height="80">
  </section>
  <footer>
    <img src="/social/facebook-icon.png" alt="Facebook">
    <img src="/img/visa-logo.png" alt="Visa accepted">
    <img src="https://t.example/track.gif?id=1" alt="" width="1" height="1">
  </footer>
</body></html>
"""

BASE_URL = "https://harborview.example/"


def _ctx(html, url=BASE_URL):
    # Force soup=None so the regex path (the one that ships everywhere) is tested.
    return ExtractCtx(html=html, soup=None, url=url, audit={}, rec={}, config={})


def _photos(html, url=BASE_URL):
    out = photos_mod.extract({"website": url}, _ctx(html, url))
    val = out.get("photo_urls", "")
    return val.split("|") if val else []


def test_returns_pipe_joined_absolute_urls():
    urls = _photos(PAGE)
    assert urls, "expected some photo urls"
    assert len(urls) <= 5
    for u in urls:
        assert u.startswith("https://"), u
        assert "://harborview.example/" in u or u.startswith("https://harborview.example")


def test_logos_icons_sprites_pixels_excluded():
    blob = "|".join(_photos(PAGE)).lower()
    for bad in (
        "logo",
        "favicon",
        "sprite",
        "arrow",
        "facebook-icon",
        "visa",
        "track.gif",
        ".svg",
        ".ico",
    ):
        assert bad not in blob, f"junk leaked through: {bad} in {blob}"


def test_real_content_photos_kept():
    blob = "|".join(_photos(PAGE)).lower()
    assert "storefront-hero.jpg" in blob
    assert "interior-1.jpg" in blob
    # latte art comes from a srcset — first candidate should be picked
    assert "latte-art-480.jpg" in blob


def test_og_image_captured_and_ranked_first():
    urls = _photos(PAGE)
    assert urls[0] == "https://harborview.example/img/og-cover.jpg", urls


def test_css_background_hero_captured():
    blob = "|".join(_photos(PAGE)).lower()
    assert "hero-bg.jpg" in blob


def test_tiny_declared_dims_dropped():
    blob = "|".join(_photos(PAGE)).lower()
    # 80x80 team thumb and 1x1 tracker must be gone
    assert "team-thumb" not in blob


def test_data_uri_and_gradient_not_emitted():
    html = """
    <html><body>
      <img src="data:image/png;base64,iVBORw0KGgo=" alt="inline">
      <div style="background: linear-gradient(#000,#fff)"></div>
      <img src="/img/real-photo.jpg" alt="real">
    </body></html>
    """
    urls = _photos(html)
    assert urls == ["https://harborview.example/img/real-photo.jpg"], urls


def test_empty_html_returns_empty_dict():
    assert photos_mod.extract({}, _ctx(None)) == {}
    assert photos_mod.extract({}, _ctx("")) == {}


def test_no_usable_images_returns_empty_dict():
    html = "<html><body><img src='/logo.png'><img src='/icons/x.svg'></body></html>"
    assert photos_mod.extract({"website": BASE_URL}, _ctx(html)) == {}


def test_relative_urls_absolutized_against_page_url():
    html = "<html><body><img src='photos/a.jpg' alt='a'></body></html>"
    urls = _photos(html, "https://shop.example/about/")
    assert urls == ["https://shop.example/about/photos/a.jpg"], urls


def test_caps_at_five_photos():
    imgs = "".join(f"<img src='/p/photo{i}.jpg' alt='photo {i}'>" for i in range(12))
    urls = _photos(f"<html><body>{imgs}</body></html>")
    assert len(urls) == 5, urls


def test_discoverable_and_dispatched_via_registry():
    reg = reload_extractors()
    names = [n for n, _ in reg]
    assert "photos" in names, names
    rec = {
        "name": "Harborview Cafe",
        "audit": {"html": PAGE, "final_url": BASE_URL, "reachable": True},
    }
    run_extractors(rec, build_ctx(rec))
    assert rec.get("photo_urls")
    assert "storefront-hero.jpg" in rec["photo_urls"]
    assert "logo" not in rec["photo_urls"].lower()


def _run_all():
    fns = [g for n, g in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"  ERROR {fn.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    return failed


if __name__ == "__main__":
    raise SystemExit(_run_all())

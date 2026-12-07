"""Business-type filtering: what people type -> what each source understands (offline)."""

import threading

import pytest

from leadgen import categories as c
from leadgen import get_vertical, pipeline, run_pipeline
from leadgen.sources import _overpass_body


def test_keywords_are_cleaned_deduped_and_capped():
    assert c.normalize_keywords("Plumbers, hair salons; ELECTRICIAN\n plumbers") == [
        "Plumbers",
        "hair salons",
        "ELECTRICIAN",
    ]
    assert c.normalize_keywords(["a b", "  ", "x" * 99])[1] == "x" * 40
    assert len(c.normalize_keywords(",".join(f"k{i}" for i in range(40)))) == c.MAX_KEYWORDS
    assert c.normalize_keywords("<script>alert(1)</script>") == ["scriptalert1script"]
    assert c.normalize_keywords(None) == [] and c.normalize_keywords("") == []


def test_expand_handles_plurals_synonyms_and_unknown_words():
    t = c.expand("plumbers")
    assert {"plumber", "plumbing"} <= set(t)
    assert {"hairdresser", "barber", "salon"} <= set(c.expand("hair salon"))
    assert {"car_repair", "mechanic"} <= set(c.expand("auto repair"))
    assert "pizzeria" in c.expand("restaurant")
    assert "zeppelin" in c.expand("zeppelin")  # not in any group: used literally
    assert c.expand("") == [] and c.expand(None) == []


def test_whole_word_matching_does_not_confuse_bar_and_barber():
    bar = c.expand("bar")
    assert c.matches({"category": "bar", "name": "Joe's"}, bar)
    assert not c.matches({"category": "barber", "name": "Joe's"}, bar)
    assert not c.matches({"category": "restaurant", "name": "Barbara's Kitchen"}, bar)


def test_matching_reads_category_name_and_compounds():
    plumb = c.expand("plumber")
    assert c.matches({"category": "business license", "name": "Acme Plumbing LLC"}, plumb)
    assert not c.matches({"category": "business license", "name": "Acme Roofing"}, plumb)
    assert c.matches({"category": "shop=car_repair", "name": "x"}, c.expand("auto repair"))
    assert c.matches(
        {"category": "x", "alt_categories": ["dentist", "clinic"], "name": "y"}, c.expand("dentist")
    )
    assert c.matches({"category": "anything"}, [])  # no terms = no filter


def test_osm_filters_cover_the_keys_a_business_can_live_under():
    f = c.osm_filters(["plumber", "plumbing"])
    assert "craft~^(plumber|plumbing)$" in f and "shop~^(plumber|plumbing)$" in f
    assert c.osm_filters(["bad;term", "x"]) == [] and c.osm_filters([]) == []


def test_overpass_query_uses_case_insensitive_named_regex_filters():
    body = _overpass_body((1, 2, 3, 4), ["craft~^(plumber|plumbing)$", "shop"])
    assert 'nwr["craft"~"^(plumber|plumbing)$",i]["name"](1,2,3,4);' in body
    assert 'nwr["shop"]["name"](1,2,3,4);' in body


def test_npi_taxonomy_names():
    assert c.npi_taxonomies("dentist, chiropractor") == ["Dentist", "Chiropractor"]


# ── through the pipeline ──────────────────────────────────────────────────────
def test_demo_run_keeps_only_the_wanted_types():
    leads = run_pipeline(
        get_vertical("web_design"),
        "(demo)",
        demo=True,
        categories="plumber, cafe",
        log=lambda *_: None,
    )
    assert {r["name"] for r in leads} == {"Summit Plumbing Co", "Sunrise Cafe"}


def test_each_source_receives_the_translated_filter(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        pipeline,
        "overture_collect",
        lambda bbox, cats, limit, log: seen.setdefault("overture", cats) and [],
    )
    monkeypatch.setattr(
        pipeline, "osm_collect", lambda bbox, tags, log: seen.setdefault("osm", tags) and []
    )
    monkeypatch.setattr(
        pipeline,
        "foursquare_collect",
        lambda bbox, cats, limit, log: seen.setdefault("fsq", cats) and [],
    )
    monkeypatch.setattr(
        pipeline, "npi_collect", lambda label, **kw: seen.setdefault("npi", kw["taxonomies"]) and []
    )
    run_pipeline(
        get_vertical("web_design"), "austin_tx", sources=("overture", "osm", "foursquare", "npi"),
        categories=["dentist"], enrich=False, log=lambda *_: None,
    )  # fmt: skip
    assert "dentist" in seen["overture"] and seen["fsq"] == seen["overture"]
    assert "amenity~^(" in " ".join(seen["osm"]) and "dentist" in " ".join(seen["osm"])
    assert seen["npi"] == ["Dentist"]


def test_without_categories_the_verticals_own_targeting_is_used(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        pipeline, "osm_collect", lambda bbox, tags, log: seen.setdefault("osm", tags) and []
    )
    v = get_vertical("web_design")
    run_pipeline(v, "austin_tx", sources=("osm",), enrich=False, log=lambda *_: None)
    assert seen["osm"] == v.osm_tags


def test_a_set_cancel_event_stops_the_run_before_any_network_work(monkeypatch):
    monkeypatch.setattr(pipeline, "overture_collect", lambda *a, **k: pytest.fail("collected"))
    ev = threading.Event()
    ev.set()
    with pytest.raises(pipeline.RunCancelled):
        run_pipeline(get_vertical("web_design"), "austin_tx", cancel=ev, log=lambda *_: None)


def test_your_own_list_needs_no_geocoding(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "resolve_market", lambda m: pytest.fail("geocoded"))
    f = tmp_path / "list.csv"
    f.write_text("Business Name,Website,Email\nAcme,,hi@acme.example\n", encoding="utf-8")
    v = get_vertical("web_design")
    leads = run_pipeline(
        v, "(your list)", sources=("localfile",), enrich=False, verify_emails=False,
        config_override={"localfile_path": str(f)}, log=lambda *_: None,
    )  # fmt: skip
    assert [r["name"] for r in leads] == ["Acme"] and leads[0]["email"] == "hi@acme.example"
    assert leads[0]["source"] == "localfile" and leads[0]["id"].startswith("k:acme")

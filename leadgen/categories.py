"""
"What kind of business?" — the filter people actually mean when they ask for
"plumbers in Austin".

A *vertical* says what problem a business has (no website, no booking, ...). A
*business type* says which businesses to look at. This module turns what a person
types ("plumbers, hair salons") into the vocabulary each data source speaks:

  * Overture / Foursquare get a list of category substrings for their SQL filter,
  * OpenStreetMap gets tag filters (craft=plumber, shop=hairdresser, ...),
  * NPI gets provider taxonomy names,

and afterwards ``matches()`` re-checks every record with whole-word matching, so
"bar" never matches "barber" and a generic business-licence row only survives if
its *name* says what it is. Unknown words are used literally, so any type works;
the synonym groups below just make the common ones work well.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

MAX_KEYWORDS = 12

# Each group is a set of words that mean the same trade. A keyword that equals any
# member pulls in the whole group. Keep groups narrow: "office" or "shop" would
# swallow half the map.
SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("restaurant", "diner", "bistro", "eatery", "fast_food", "pizzeria", "pizza"),
    ("cafe", "coffee", "coffee_shop", "espresso"),
    ("bakery", "patisserie"),
    ("bar", "pub", "tavern", "brewery", "taproom", "brewpub"),
    ("winery", "wine", "vineyard", "tasting_room"),
    (
        "salon",
        "hair",
        "hairdresser",
        "hair_salon",
        "barber",
        "barbershop",
        "beauty",
        "beauty_salon",
    ),
    ("nail", "nails", "nail_salon"),
    ("spa", "massage", "day_spa"),
    ("plumber", "plumbing"),
    ("electrician", "electrical", "electric"),
    ("hvac", "heating", "air_conditioning", "heating_ventilation_air_conditioning"),
    ("roofer", "roofing", "roof"),
    ("contractor", "general_contractor", "builder", "construction", "carpenter", "handyman"),
    ("landscaper", "landscaping", "landscape", "gardener", "lawn", "tree_service"),
    ("painter", "painting"),
    ("cleaning", "cleaner", "janitorial", "maid"),
    (
        "auto_repair",
        "car_repair",
        "mechanic",
        "garage",
        "auto_service",
        "body_shop",
        "tire",
        "tyres",
    ),
    ("car_wash", "detailing"),
    ("towing", "tow", "wrecker"),
    ("dentist", "dental", "orthodontist"),
    ("doctor", "doctors", "physician", "clinic", "medical", "family_medicine", "general_practice"),
    ("chiropractor", "chiropractic"),
    ("veterinary", "vet", "veterinarian", "animal_hospital"),
    ("pet", "pet_grooming", "groomer", "kennel", "pet_store"),
    ("gym", "fitness", "fitness_centre", "yoga", "pilates", "crossfit"),
    ("hotel", "motel", "inn", "lodging", "guest_house", "bed_and_breakfast"),
    ("lawyer", "attorney", "law", "legal"),
    ("accountant", "accounting", "tax", "bookkeeper", "cpa"),
    ("real_estate", "realtor", "real_estate_agent", "estate_agent"),
    ("insurance",),
    ("photographer", "photography"),
    ("florist", "flowers"),
    ("jeweler", "jewelry"),
    ("pharmacy", "chemist", "drugstore"),
)

# One-click suggestions for the GUI (and --help); free text is always accepted.
SUGGESTIONS: tuple[str, ...] = (
    "restaurant",
    "cafe",
    "bar",
    "hair salon",
    "plumber",
    "electrician",
    "hvac",
    "roofer",
    "contractor",
    "landscaper",
    "auto repair",
    "dentist",
    "doctor",
    "veterinarian",
    "gym",
    "lawyer",
    "accountant",
    "real estate",
    "florist",
    "photographer",
)

# OSM keys a business-type word can live under.
OSM_KEYS = ("shop", "craft", "office", "amenity", "healthcare", "tourism", "leisure")


def _norm(word: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(word).lower()).strip("_")


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def normalize_keywords(raw: str | Iterable[str] | None) -> list[str]:
    """Clean what a person typed into a short list of readable keywords.

    Accepts a string (comma / semicolon / newline separated) or a list. Keeps
    letters, digits, spaces and hyphens; drops duplicates; caps the count and
    each keyword's length so a pasted paragraph cannot become a giant query.
    """
    if raw is None:
        return []
    parts: list[str] = []
    for item in [raw] if isinstance(raw, str) else list(raw):
        parts.extend(re.split(r"[,;\n]+", str(item)))
    out: list[str] = []
    for p in parts:
        k = re.sub(r"[^A-Za-z0-9 \-]", "", p).strip()[:40]
        if k and k.lower() not in {x.lower() for x in out}:
            out.append(k)
    return out[:MAX_KEYWORDS]


def expand(keywords: str | Iterable[str] | None) -> list[str]:
    """Search terms for a list of keywords: the words themselves (singular and
    plural forms) plus every synonym group they belong to. Underscore-joined,
    lowercase, sorted. An empty/blank input returns []."""
    terms: set[str] = set()
    for kw in normalize_keywords(keywords):
        base = _norm(kw)
        if not base:
            continue
        forms = {base, _singular(base)}
        forms |= {base + "s"} if not base.endswith("s") else set()
        terms |= forms
        for group in SYNONYM_GROUPS:
            if forms & set(group):
                terms |= set(group)
    return sorted(t for t in terms if len(t) >= 2)


def matches(rec: dict, terms: list[str]) -> bool:
    """True when the record looks like one of the wanted types. No terms = no filter.

    A single word must equal a whole word in the category or name ("bar" does not
    match "barber"); a compound ("car_repair") may match across words.
    """
    if not terms:
        return True
    alt = rec.get("alt_categories") or ""
    if isinstance(alt, (list, tuple)):
        alt = " ".join(map(str, alt))
    text = " ".join(
        str(x or "")
        for x in (rec.get("category"), rec.get("category_normalized"), alt, rec.get("name"))
    )
    joined = _norm(text)
    words = set(joined.split("_")) - {""}
    for t in terms:
        if "_" in t:
            if f"_{t}_" in f"_{joined}_":
                return True
        elif t in words:
            return True
    return False


def osm_filters(terms: list[str]) -> list[str]:
    """Overpass tag filters ("key~^(a|b)$") covering the terms under every key a
    business type can live under. [] when there are no usable terms."""
    safe = sorted({t for t in terms if re.fullmatch(r"[a-z0-9_]{2,}", t)})
    if not safe:
        return []
    alternation = "|".join(safe)
    return [f"{key}~^({alternation})$" for key in OSM_KEYS]


def npi_taxonomies(keywords: str | Iterable[str] | None) -> list[str]:
    """Provider taxonomy names for the NPI registry ("hair salon" is not a provider
    type, but "dentist" and "chiropractor" are; unknown ones simply match nothing)."""
    return [k.title() for k in normalize_keywords(keywords)]

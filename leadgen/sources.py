"""
Data sources — collect the raw business universe for a bbox.

Two free, no-key sources, both already proven in this repo:
  - overture_collect(): Overture Maps Places via DuckDuckDB+S3 (national, CC-BY)
  - osm_collect():      OpenStreetMap via Overpass (live, ODbL)

Both return a list of normalized lead dicts with the same shape so the rest of
the pipeline is source-agnostic:
  {name, category, website, phone, email, address, city, state, zip,
   lat, lon, brand, source, source_url}
"""

from __future__ import annotations

import re
import time

import requests

from .audit import user_agent

# ───────────────────────── Overture (bulk, national) ─────────────────────────
FALLBACK_RELEASE = "2026-05-20.0"


def _overture_release_exists(con, release: str) -> bool:
    """True if `release` actually has readable place files (no silent bad release)."""
    if not release:
        return False
    try:
        probe = (
            f"s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/part-00000-*"
        )
        rows = con.execute(f"SELECT 1 FROM glob('{probe}') LIMIT 1").fetchall()  # nosec B608
        return bool(rows)
    except Exception:
        return False


def _overture_release(con, log=print) -> str:
    """Detect the newest Overture release. If detection fails, fall back to the
    pinned release ONLY after warning AND verifying it still exists; if the
    fallback is gone too, raise a clear error instead of silently streaming a
    dead release that would make every query return zero rows."""
    detected = None
    try:
        pat = "s3://overturemaps-us-west-2/release/202[0-9]-*/theme=places/type=place/part-00000-*"
        rows = con.execute(
            "SELECT DISTINCT regexp_extract(file, 'release/([^/]+)/', 1) AS rel "
            f"FROM glob('{pat}') WHERE rel <> '' ORDER BY rel DESC LIMIT 1"  # nosec B608 - constant
        ).fetchall()
        if rows and rows[0][0]:
            detected = rows[0][0]
    except Exception as e:
        log(
            f"  WARNING: Overture release auto-detection failed "
            f"({type(e).__name__}: {e}); trying pinned fallback {FALLBACK_RELEASE}."
        )
    if detected:
        return detected
    log(
        f"  WARNING: could not auto-detect an Overture release; "
        f"validating pinned fallback {FALLBACK_RELEASE}…"
    )
    if _overture_release_exists(con, FALLBACK_RELEASE):
        log(f"  Overture: using validated fallback release {FALLBACK_RELEASE}.")
        return FALLBACK_RELEASE
    raise RuntimeError(
        "Overture release detection failed and the pinned fallback "
        f"'{FALLBACK_RELEASE}' is not readable on S3 — update FALLBACK_RELEASE in "
        "leadgen/sources.py to a current release (see s3://overturemaps-us-west-2/release/)."
    )


def overture_collect(
    bbox, categories: list[str] | None = None, limit: int | None = None, log=print
) -> list[dict]:
    """Stream Overture Places for a bbox, optionally filtered to category substrings."""
    try:
        import duckdb
    except ImportError:
        raise RuntimeError("overture_collect needs duckdb: pip install duckdb") from None

    south, west, north, east = bbox
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    release = _overture_release(con, log=log)
    log(f"  Overture release {release}; streaming bbox…")
    s3 = f"s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*"

    cat_clause = ""
    if categories:
        ors = " OR ".join("lower(categories.primary) LIKE ?" for _ in categories)
        cat_clause = f"AND ({ors})"
    params = [f"%{c.lower()}%" for c in (categories or [])]

    # Only constants, int(limit) and `?`-placeholder clauses are interpolated; the
    # bbox and category values are bound as parameters below.
    sql = f"""  # nosec B608 - constants + int(limit) only; values bound via `?`
      SELECT id AS source_id,
             names.primary AS name,
             categories.primary AS category,
             CASE WHEN length(websites)>0 THEN websites[1] END AS website,
             CASE WHEN length(phones)>0   THEN phones[1]   END AS phone,
             CASE WHEN length(emails)>0   THEN emails[1]   END AS email,
             addresses[1].freeform AS address,
             addresses[1].locality AS city,
             addresses[1].region   AS state,
             addresses[1].postcode AS zip,
             brand.names.primary AS brand,
             bbox.xmin AS lon, bbox.ymin AS lat
      FROM read_parquet('{s3}', hive_partitioning=1)
      WHERE bbox.xmin BETWEEN ? AND ?
        AND bbox.ymin BETWEEN ? AND ?
        AND names.primary IS NOT NULL
        {cat_clause}
      {f"LIMIT {int(limit)}" if limit else ""}
    """
    cols = [
        "source_id",
        "name",
        "category",
        "website",
        "phone",
        "email",
        "address",
        "city",
        "state",
        "zip",
        "brand",
        "lon",
        "lat",
    ]
    bound = [float(west), float(east), float(south), float(north)] + params
    rows = con.execute(sql, bound).fetchall()
    out = []
    for r in rows:
        rec = dict(zip(cols, r, strict=False))
        rec["source"] = "overture"
        rec["source_id"] = str(rec.get("source_id") or "")
        rec["source_url"] = ""
        out.append(rec)
    log(f"  Overture: {len(out)} businesses")
    return out


# ───────────────────────── OSM / Overpass (live) ─────────────────────────────
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
RETRY_STATUS = {429, 502, 503, 504}

# Shared retry policy for the requests-based collectors (Socrata, NPI, ArcGIS).
# Mirrors the Overpass retry: one transient hiccup (a RETRY_STATUS code or a
# RequestException) shouldn't drop a whole source. Backoff is short so it stays
# offline-test-friendly (a patched requests that returns 200 never sleeps).
RETRY_ATTEMPTS = 3
RETRY_BACKOFF = 2.0  # seconds, multiplied by attempt index (2s, 4s, …)


def _get_json_retry(url, *, params=None, timeout=20, log=print, label="request", sleep=None):
    """GET `url` and return its parsed JSON, retrying transient failures.

    Returns the decoded JSON on a 200 response. On a non-retryable status, on a
    persistent failure after RETRY_ATTEMPTS, or on a JSON-decode error, returns
    None (the caller treats that as "no rows from this source"). Retries on the
    shared RETRY_STATUS codes and on requests.RequestException with backoff.

    `sleep` is injectable so tests can run with zero real delay; when None it
    resolves to time.sleep at call time (so monkeypatching time.sleep works too).
    """
    if sleep is None:
        sleep = time.sleep
    last = ""
    for attempt in range(RETRY_ATTEMPTS):
        try:
            r = requests.get(
                url, params=params, headers={"User-Agent": user_agent()}, timeout=timeout
            )
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError as e:
                    log(f"  {label}: bad JSON ({e})")
                    return None
            last = f"HTTP {r.status_code}"
            if r.status_code in RETRY_STATUS and attempt < RETRY_ATTEMPTS - 1:
                log(f"  {label}: {last}, retrying ({attempt + 1}/{RETRY_ATTEMPTS - 1})…")
                sleep(RETRY_BACKOFF * (attempt + 1))
                continue
            log(f"  {label} failed: {last}")
            return None
        except requests.exceptions.RequestException as e:
            last = type(e).__name__
            if attempt < RETRY_ATTEMPTS - 1:
                log(f"  {label}: {last}, retrying ({attempt + 1}/{RETRY_ATTEMPTS - 1})…")
                sleep(RETRY_BACKOFF * (attempt + 1))
                continue
            log(f"  {label} failed: {last}")
            return None
    return None


def _overpass_body(bbox, tag_filters: list[str], timeout: int = 60) -> str:
    """Build the Overpass QL query body (no network). '' if no usable filters."""
    south, west, north, east = bbox
    bb = f"({south},{west},{north},{east})"
    parts = []
    for tf in tag_filters:
        if re.match(r"^[a-z_:]+~", tf):
            # Regex filter ("craft~^(plumber|plumbing)$"), case-insensitive, named only.
            k, v = tf.split("~", 1)
            parts.append(f'nwr["{k}"~"{v}",i]["name"]{bb};')
        elif "=" in tf:
            k, v = tf.split("=", 1)
            parts.append(f'nwr["{k}"="{v}"]{bb};')
        else:
            # Key-only filter (e.g. "shop", "craft", "office"): match ANY value of
            # that key, but require a name so we get businesses, not unnamed nodes.
            parts.append(f'nwr["{tf}"]["name"]{bb};')
    if not parts:
        return ""
    return f"[out:json][timeout:{timeout}];\n(\n  " + "\n  ".join(parts) + "\n);\nout center tags;"


def _overpass_query(bbox, tag_filters: list[str], timeout: int = 60) -> list[dict]:
    body = _overpass_body(bbox, tag_filters, timeout)
    if not body:
        return []
    errors = []
    for endpoint in OVERPASS_ENDPOINTS:
        for attempt in range(2):
            try:
                r = requests.post(  # nosec B113 - timeout is set (computed)
                    endpoint, data=body, headers={"User-Agent": user_agent()}, timeout=timeout + 10
                )
                if r.status_code == 200:
                    return r.json().get("elements", [])
                errors.append(f"HTTP {r.status_code}")
                if r.status_code in RETRY_STATUS and attempt == 0:
                    time.sleep(2)
                    continue
                break
            except requests.exceptions.RequestException as e:
                errors.append(type(e).__name__)
                if attempt == 0:
                    time.sleep(2)
                    continue
                break
    raise RuntimeError("All Overpass mirrors failed (" + "; ".join(errors) + ")")


def osm_collect(bbox, osm_tags: list[str], log=print) -> list[dict]:
    """Query Overpass for the given OSM tags within bbox; normalize to lead dicts."""
    els = _overpass_query(bbox, osm_tags)
    out = []
    for el in els:
        tags = el.get("tags", {})
        name = tags.get("name") or tags.get("operator")
        if not name:
            continue
        line1 = " ".join(tags.get(k, "") for k in ("addr:housenumber", "addr:street")).strip()
        category = (
            tags.get("shop")
            or tags.get("craft")
            or tags.get("office")
            or tags.get("amenity")
            or tags.get("tourism")
            or ""
        )
        out.append(
            {
                "name": name.strip(),
                "category": category,
                "website": (tags.get("website") or tags.get("contact:website") or "").strip(),
                "phone": (tags.get("phone") or tags.get("contact:phone") or "").strip(),
                "email": (tags.get("email") or tags.get("contact:email") or "").strip(),
                "address": ", ".join(p for p in [line1, tags.get("addr:city", "")] if p),
                "city": tags.get("addr:city", ""),
                "state": tags.get("addr:state", ""),
                "zip": tags.get("addr:postcode", ""),
                "brand": tags.get("brand", ""),
                "lat": el.get("lat") or (el.get("center") or {}).get("lat"),
                "lon": el.get("lon") or (el.get("center") or {}).get("lon"),
                "source": "osm",
                "source_id": f"{el['type']}/{el['id']}",
                "source_url": f"https://www.openstreetmap.org/{el['type']}/{el['id']}",
            }
        )
    log(f"  OSM: {len(out)} named businesses")
    return out


# ─────────────────── Socrata open data (no key) ──────────────────────────────
# Many US cities/counties publish business-license / -registration data on
# Socrata portals. The Discovery API (no key) finds datasets; SODA reads them.
# Coverage is per-jurisdiction and patchy, but it surfaces a kind of lead the maps
# can't: brand-new, just-licensed businesses that don't have a website yet.
SOCRATA_CATALOG = "http://api.us.socrata.com/api/catalog/v1"

# Column-name aliases seen across portals → our normalized fields.
_SOCRATA_FIELDS = {
    "name": (
        "business_name",
        "dba_name",
        "dba",
        "doing_business_as",
        "company_name",
        "licensee_name",
        "account_name",
        "name",
        "ownername",
        "owner_name",
        "business",
        "company",
        "organization",
        "organisation",
        "firm",
        "account",
    ),
    "address": (
        "address",
        "business_address",
        "street_address",
        "full_address",
        "location_address",
        "premise_address",
        "site_address",
        "address_line_1",
        "location",
        "geocoded_column",
    ),
    "city": ("city", "business_city", "physical_city", "mail_city"),
    "state": ("state", "business_state", "physical_state"),
    "zip": ("zip", "zip_code", "zipcode", "postal_code", "business_zip"),
    "phone": (
        "phone",
        "phone_number",
        "business_phone",
        "telephone",
        "tel",
        "mobile",
        "contact_phone",
    ),
    "website": (
        "website",
        "url",
        "web",
        "web_address",
        "site",
        "web_site",
        "homepage",
        "domain",
    ),
    "email": ("email", "email_address", "e_mail", "contact_email", "business_email"),
    "category": (
        "category",
        "type",
        "business_type",
        "industry",
        "niche",
        "sic_description",
        "naics_description",
    ),
}


def _norm_key(k: object) -> str:
    """'Business Name ' / 'E-mail' -> 'business_name' / 'e_mail': spreadsheet headers
    are written for people, so match them the way a person reads them."""
    return re.sub(r"[^a-z0-9]+", "_", str(k).lower()).strip("_")


def _first_field(row: dict, keys) -> str:
    for k in keys:
        v = row.get(k)
        if isinstance(v, dict):  # SODA "location"/"human_address" columns
            v = v.get("human_address") or v.get("address") or ""
        if v:
            return str(v).strip()
    return ""


def _socrata_map_row(row: dict) -> dict | None:
    row = {_norm_key(k): v for k, v in row.items()}
    name = _first_field(row, _SOCRATA_FIELDS["name"])
    if not name:
        return None
    city = _first_field(row, _SOCRATA_FIELDS["city"])
    addr = _first_field(row, _SOCRATA_FIELDS["address"])
    return {
        "name": name,
        "category": _first_field(row, _SOCRATA_FIELDS["category"]) or "business license",
        "website": _first_field(row, _SOCRATA_FIELDS["website"]) or None,
        "phone": _first_field(row, _SOCRATA_FIELDS["phone"]) or None,
        "email": _first_field(row, _SOCRATA_FIELDS["email"]) or None,
        "address": ", ".join(p for p in [addr, city] if p),
        "city": city,
        "state": _first_field(row, _SOCRATA_FIELDS["state"]),
        "zip": _first_field(row, _SOCRATA_FIELDS["zip"]),
        "brand": "",
        "lat": None,
        "lon": None,
        "source": "socrata",
        "source_id": "",
        "source_url": "",
    }


def _locality_terms(market_label: str) -> str:
    """Best-effort 'city' string from a market label for catalog search.
    'Austin, Texas' → 'Austin';  'austin_tx' → 'austin';  display names → first part."""
    s = (market_label or "").replace("_", " ").strip()
    s = s.split(",")[0].strip()
    # drop a trailing 2-letter state token (e.g. 'austin tx')
    toks = s.split()
    if len(toks) > 1 and len(toks[-1]) == 2:
        toks = toks[:-1]
    return " ".join(toks).strip()


def socrata_collect(
    market_label: str, *, limit: int | None = None, log=print, datasets: list[dict] | None = None
) -> list[dict]:
    """Find recently-licensed businesses from Socrata open-data portals (no key).

    datasets: optional explicit [{"domain":..., "id":...}] to read directly,
    bypassing catalog search (the reliable path for a portal you already know).
    Otherwise we search the Discovery API for the market's locality.
    """
    city = _locality_terms(market_label)
    candidates: list[dict] = list(datasets or [])

    if not candidates:
        if not city:
            log("  Socrata: no locality to search; skipping.")
            return []
        data = _get_json_retry(
            SOCRATA_CATALOG,
            params={"q": f"{city} business license", "only": "dataset", "limit": "20"},
            timeout=20,
            log=log,
            label="Socrata catalog search",
        )
        if data is None:  # transient failure exhausted retries
            return []
        results = data.get("results", []) if isinstance(data, dict) else []
        city_l = city.lower()
        for res in results:
            meta, resource = res.get("metadata", {}), res.get("resource", {})
            domain, ds_id = meta.get("domain", ""), resource.get("id", "")
            nm = (resource.get("name", "") or "").lower()
            if not domain or not ds_id:
                continue
            # keep license/registration datasets that look tied to this locality
            looks_license = any(
                w in nm for w in ("business", "licen", "registration", "tax certif")
            )
            looks_local = city_l in nm or city_l.replace(" ", "") in domain.lower()
            if looks_license and looks_local:
                candidates.append({"domain": domain, "id": ds_id, "name": resource.get("name", "")})
        log(f"  Socrata: '{city}' -> {len(candidates)} matching dataset(s)")

    out: list[dict] = []
    per = min(1000, limit or 1000)
    for ds in candidates[:3]:
        url = f"https://{ds['domain']}/resource/{ds['id']}.json"
        rows = _get_json_retry(
            url,
            params={"$limit": str(per)},
            timeout=25,
            log=log,
            label=f"Socrata read ({ds['domain']})",
        )
        if rows is None:
            continue
        got = 0
        for row in rows if isinstance(rows, list) else []:
            rec = _socrata_map_row(row)
            if rec:
                rec["source_url"] = f"https://{ds['domain']}/d/{ds['id']}"
                out.append(rec)
                got += 1
            if limit and len(out) >= limit:
                break
        log(f"    {ds.get('name') or ds['id']}: {got} records")
        if limit and len(out) >= limit:
            break
    log(f"  Socrata: {len(out)} businesses")
    return out


# ─────────────────── NPI registry / NPPES (no key) ───────────────────────────
# CMS's national registry of every US healthcare provider — dentists, doctors,
# clinics, pharmacies, chiropractors, PT, optometry, etc. Public API, no key.
# It has no website field, which makes its records prime web_design leads.
NPI_API = "https://npiregistry.cms.hhs.gov/api/"

_US_STATES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "district of columbia": "DC",
}


def _city_state(market_label: str) -> tuple[str, str]:
    """Best-effort (city, 2-letter-state) from a market label. '' state if unknown."""
    raw = (market_label or "").replace("_", " ").strip()
    parts = [p.strip() for p in raw.split(",") if p.strip()] or [raw]
    city = parts[0]
    state = ""
    # look for a US state (full name anywhere, or a trailing 2-letter token)
    for p in parts:
        if p.lower() in _US_STATES:
            state = _US_STATES[p.lower()]
            break
    if not state:
        toks = raw.split()
        if len(toks) > 1 and len(toks[-1]) == 2 and toks[-1].isalpha():
            state = toks[-1].upper()
            if city.lower().endswith(" " + toks[-1].lower()):
                city = city[: -(len(toks[-1]) + 1)].strip()
    return city, state


def _npi_map(res: dict) -> dict | None:
    b = res.get("basic", {}) or {}
    name = (
        b.get("organization_name") or f"{b.get('first_name', '')} {b.get('last_name', '')}".strip()
    )
    if not name:
        return None
    addrs = res.get("addresses", []) or []
    loc: dict = next(
        (a for a in addrs if a.get("address_purpose") == "LOCATION"), addrs[0] if addrs else {}
    )
    taxes = res.get("taxonomies", []) or []
    primary: dict = next((t for t in taxes if t.get("primary")), taxes[0] if taxes else {})
    line1 = (loc.get("address_1") or "").strip()
    city = (loc.get("city") or "").title()
    return {
        "name": name,
        "category": primary.get("desc", ""),
        "website": None,  # NPI carries no website — that's the point
        "phone": loc.get("telephone_number"),
        "email": None,
        "address": ", ".join(p for p in [line1, city] if p),
        "city": city,
        "state": loc.get("state", ""),
        "zip": (loc.get("postal_code") or "")[:5],
        "brand": "",
        "lat": None,
        "lon": None,
        "source": "npi",
        "source_id": str(res.get("number") or ""),
        "source_url": f"https://npiregistry.cms.hhs.gov/provider-view/{res.get('number', '')}",
    }


def npi_collect(
    market_label: str, *, limit: int | None = None, log=print, taxonomies: list[str] | None = None
) -> list[dict]:
    """Healthcare providers in a city/state from the NPPES registry (no key).

    taxonomies: optional specialty filters (e.g. ["Dentist", "Chiropractor"]);
    None pulls all. Pulls organizations (NPI-2) first, then individuals (NPI-1).
    """
    city, state = _city_state(market_label)
    if not (city and state):
        log(f"  NPI: needs a US city + state (got '{market_label}'); skipping.")
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for et in ("NPI-2", "NPI-1"):  # orgs (businesses) first
        tax_filters: list[str | None] = list(taxonomies) if taxonomies else [None]
        for tax in tax_filters:
            skip = 0
            while skip <= 1000:
                params = {
                    "version": "2.1",
                    "city": city,
                    "state": state,
                    "enumeration_type": et,
                    "limit": "200",
                    "skip": str(skip),
                }
                if tax:
                    params["taxonomy_description"] = tax
                data = _get_json_retry(
                    NPI_API, params=params, timeout=20, log=log, label="NPI request"
                )
                results = data.get("results", []) if isinstance(data, dict) else []
                for res in results:
                    rec = _npi_map(res)
                    if rec and rec["name"].lower() not in seen:
                        seen.add(rec["name"].lower())
                        out.append(rec)
                if len(results) < 200 or (limit and len(out) >= limit):
                    break
                skip += 200
                time.sleep(0.2)
            if limit and len(out) >= limit:
                break
        if limit and len(out) >= limit:
            break
    log(f"  NPI: {len(out)} providers in {city}, {state}")
    return out[:limit] if limit else out


# ─────────────────── Foursquare OS Places (no key, slow) ─────────────────────
# Foursquare's open Places dataset via the public source.coop mirror (frozen
# 2024-11-19 snapshot, ~100M places WITH website/phone/social fields). No key,
# but the mirror can't be pruned by area, so a query scans the whole dataset
# (~1-2 min). Ship it as an opt-in "deep" source, off by default.
FSQ_BASE = "s3://us-west-2.opendata.source.coop/fused/fsq-os-places/2024-11-19/places/*.parquet"


def foursquare_collect(
    bbox, categories: list[str] | None = None, limit: int | None = None, log=print
) -> list[dict]:
    """Foursquare OS Places for a bbox via the open mirror. Slow (full scan)."""
    try:
        import duckdb
    except ImportError:
        raise RuntimeError("foursquare_collect needs duckdb: pip install duckdb") from None
    south, west, north, east = bbox
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2'; SET s3_url_style='path';")
    log("  Foursquare: scanning the open mirror — this is slow (~1-2 min), no key…")
    cat_clause, params = "", []
    if categories:
        ors = " OR ".join(
            "lower(array_to_string(fsq_category_labels,' ')) LIKE ?" for _ in categories
        )
        cat_clause = f"AND ({ors})"
        params = [f"%{c.lower()}%" for c in categories]
    # As in overture_collect: constants + int(limit) interpolated, values bound.
    sql = f"""  # nosec B608 - constants + int(limit) only; values bound via `?`
      SELECT fsq_place_id, name, fsq_category_labels, website, tel, email,
             address, locality, region, postcode, latitude, longitude
      FROM read_parquet('{FSQ_BASE}')
      WHERE latitude BETWEEN ? AND ?
        AND longitude BETWEEN ? AND ?
        AND name IS NOT NULL {cat_clause}
      {f"LIMIT {int(limit)}" if limit else ""}
    """
    bound = [float(south), float(north), float(west), float(east)] + params
    rows = con.execute(sql, bound).fetchall()
    out = []
    for (
        pid,
        name,
        labels,
        website,
        tel,
        email,
        address,
        locality,
        region,
        postcode,
        lat,
        lon,
    ) in rows:
        out.append(
            {
                "source_id": str(pid or ""),
                "name": (name or "").strip(),
                "category": (labels[0] if labels else ""),
                "website": website or None,
                "phone": tel or None,
                "email": email or None,
                "address": ", ".join(p for p in [address, locality] if p),
                "city": locality or "",
                "state": region or "",
                "zip": postcode or "",
                "brand": "",
                "lat": lat,
                "lon": lon,
                "source": "foursquare",
                "source_url": "",
            }
        )
    log(f"  Foursquare: {len(out)} businesses")
    return out


# ─────────────────── ArcGIS feature services (no key) ────────────────────────
# Thousands of governments publish business-license / -registration layers on
# ArcGIS. Public layers are queryable with no key. Hub auto-discovery is flaky,
# so this is config-driven: pass explicit layer query URLs.
def arcgis_collect(
    market_label: str, *, limit: int | None = None, log=print, layers: list[str] | None = None
) -> list[dict]:
    """Query public ArcGIS feature-service layers (no key).

    layers: list of layer URLs ending in .../FeatureServer/<n> (or MapServer/<n>).
    Find one at hub.arcgis.com → a dataset's 'View API Resources' → the service URL.
    Without layers this no-ops with guidance (Hub search is unreliable).
    """
    if not layers:
        log(
            "  ArcGIS: no layer URLs given (config['arcgis_layers']); skipping. "
            "Pass a public .../FeatureServer/0 URL from hub.arcgis.com."
        )
        return []
    out: list[dict] = []
    for layer in layers:
        url = layer.rstrip("/") + "/query"
        data = _get_json_retry(
            url,
            params={
                "where": "1=1",
                "outFields": "*",
                "f": "json",
                "resultRecordCount": str(min(2000, limit or 2000)),
            },
            timeout=30,
            log=log,
            label=f"ArcGIS read ({layer})",
        )
        if data is None:
            continue
        feats = data.get("features", []) if isinstance(data, dict) else []
        got = 0
        for f in feats:
            rec = _socrata_map_row(f.get("attributes", {}) or {})
            if rec:
                rec["source"] = "arcgis"
                rec["category"] = "business license"
                rec["source_url"] = layer
                out.append(rec)
                got += 1
            if limit and len(out) >= limit:
                break
        log(f"    {layer.split('/services/')[-1][:40] or layer[-40:]}: {got} records")
        if limit and len(out) >= limit:
            break
    log(f"  ArcGIS: {len(out)} businesses")
    return out

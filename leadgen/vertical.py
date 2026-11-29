"""
The Vertical spec + registry.

A Vertical is a plain dataclass describing one prospecting use case. The engine
reads it; you never subclass anything. One is shipped (web_design) as a worked
example; add your own by writing one file in verticals/ and calling register().
See docs/ADD_A_VERTICAL.md.

Hook functions all take/return plain dicts so verticals stay simple and testable:

    enrich_fn(rec, ctx)  -> mutates/returns rec with extra fields  (optional)
    score_fn(rec)        -> (score:int, tier:str, reasons:str)     (required)
    opener_fn(rec)       -> str  call/email opener                 (optional)
    suppression_fn(cfg)  -> {normalized_name: competitor_label}    (optional)
    qualify_fn(rec)      -> (keep:bool, reason:str) gate verdict   (optional)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class Vertical:
    key: str  # cli id, e.g. "web_design"
    label: str  # human name, e.g. "Local businesses that need a website"

    # --- targeting: which businesses to collect ---
    overture_categories: list[str] = field(default_factory=list)  # substring match
    osm_tags: list[str] = field(default_factory=list)  # "k=v"
    keep_chains: bool = False  # drop national chains (or keep+flag them)

    # --- behavior hooks ---
    score_fn: Callable[[dict], tuple[int, str, str]] | None = None
    enrich_fn: Callable[[dict, dict], dict] | None = None
    opener_fn: Callable[[dict], str] | None = None
    suppression_fn: Callable[[dict], dict[str, str]] | None = None

    # Qualification gate: (rec) -> (keep, reason). When set, the pipeline drops
    # leads it rejects before export, so a CRM never receives a business that is
    # not really in need. None = keep every lead (backward-compatible default).
    qualify_fn: Callable[..., tuple[bool, str]] | None = None

    # --- config blob passed to hooks (fingerprints, competitor seeds, weights…) ---
    config: dict = field(default_factory=dict)

    # --- one-line description shown in the GUI/CLI ---
    description: str = ""

    # --- GUI-editable competitor seeds: {config_key, label, help} or None ---
    # When set, the GUI shows a textarea letting the user paste competitor client/
    # testimonial URLs; they're merged into config[config_key] for that run only.
    competitor_input: dict | None = None

    # --- output: (header, record_key) in column order ---
    columns: list[tuple[str, str]] = field(default_factory=list)

    def score(self, rec: dict) -> tuple[int, str, str]:
        if not self.score_fn:
            raise ValueError(f"vertical '{self.key}' has no score_fn")
        return self.score_fn(rec)

    def qualify(self, rec: dict, *, strict: bool = False) -> tuple[bool, str]:
        """(keep, reason) gate verdict. No qualify_fn -> keep everything.

        Forwards `strict` when the hook accepts it (the shared qualify.qualifies
        does) and falls back to the bare (rec) call otherwise."""
        if not self.qualify_fn:
            return True, ""
        try:
            return self.qualify_fn(rec, strict=strict)
        except TypeError:
            return self.qualify_fn(rec)


# ---- registry ----
_REGISTRY: dict[str, Vertical] = {}


def register(v: Vertical) -> Vertical:
    _REGISTRY[v.key] = v
    return v


def get_vertical(key: str) -> Vertical:
    if key not in _REGISTRY:
        raise KeyError(f"unknown vertical '{key}'. Available: {sorted(_REGISTRY)}")
    return _REGISTRY[key]


def all_verticals() -> dict[str, Vertical]:
    return dict(_REGISTRY)

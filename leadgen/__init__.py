"""
leadgen — a universal lead-generation engine.

One pipeline (collect → enrich → score → suppress → export) driven by swappable
*verticals*. A vertical defines WHAT you're prospecting for; the engine handles
HOW. See README.md and verticals/ for examples.

    from leadgen import run_pipeline, get_vertical
    leads = run_pipeline(get_vertical("web_design"), market="austin_tx")
"""

# Order matters: the verticals import `Vertical`/`register` from this package, so
# those names must exist before the verticals package is imported for its
# registration side effect. Keep isort from reordering this block.
# isort: off
from .vertical import Vertical, all_verticals, get_vertical, register
from .pipeline import run_pipeline
from . import verticals as _verticals  # noqa: F401
# isort: on

__all__ = [
    "Vertical",
    "register",
    "get_vertical",
    "all_verticals",
    "run_pipeline",
    "__version__",
]

from ._version import __version__  # noqa: E402

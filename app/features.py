"""f.* features from the night's history (Person B). Plan: "Features" section + review fixes 5, 6.

One declarative spec per keyword; one generic engine computes them all.
"""

from dataclasses import dataclass
from typing import Any

from app.models import FactContext


@dataclass(frozen=True)
class FeatureSpec:
    event_types: frozenset[str]
    key: str                       # dotted path shared with the current event, e.g. "account_id"
    window_min: int | None         # None = no window ("latest earlier event" / "mins since")
    include_current: bool          # "The current event also counts if it qualifies"
    agg: str                       # count | distinct | sum | max | latest_field | mins_since
    field: str | None = None       # value path for distinct / sum / max / latest_field
    where: tuple[tuple[str, str, Any], ...] = ()   # filters, e.g. (("success", "eq", False),)
    empty: Any = 0                 # value when nothing counts: 0 or MISSING


FEATURE_SPECS: dict[str, FeatureSpec] = {
    # TODO(B): one entry per keywords.FEATURES item (Rule Language §2, pages 11-15)
}


def compute_feature(name: str, ctx: FactContext) -> Any:
    """Value of feature `name` for ctx.event; MISSING if undefined or the key is absent."""
    # TODO(B)
    raise NotImplementedError("features.compute_feature")

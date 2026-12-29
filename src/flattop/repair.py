"""How long a damaged ship is out of action. The constants are here together so they are easy to tune.

Checked against two US carriers in 1942 (Wikipedia, "USS Enterprise (CV-6)" and "USS Saratoga (CV-3)"):
Enterprise took three bombs on 24 August and her repairs ended on 16 October, 53 days later (formula: 53).
Saratoga took a torpedo on 31 August and left Pearl Harbor on 12 November, 73 days later (formula: 84).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from flattop.model import Hit

BASE_DAYS = 14  # passage to a dockyard, survey and trials
DAYS_PER_POINT = {"bomb": 13, "torpedo": 35, "gunfire": 8, "fire": 13, "unknown": 13}
PATCHED_FACTOR = 0.5  # a hit patched at sea still needs a proper repair
TYPE_FACTOR = {"DD": 0.6, "AP": 0.6, "CL": 0.8}  # smaller ships repair faster; all other types are 1


def days_out(type_: str, hits: Sequence[Hit]) -> int:
    """Days from the last hit until the ship is back in service. 0 for a ship with no hits."""
    if not hits:
        return 0
    work = sum(DAYS_PER_POINT[h.cause] * (h.points - h.patched * (1 - PATCHED_FACTOR)) for h in hits)
    return round((BASE_DAYS + work) * TYPE_FACTOR.get(type_, 1))

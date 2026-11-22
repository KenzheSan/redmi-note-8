"""Template data shared only within one recognition session."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class VisionCache:
    """One current card-template set and one badge-template set per run."""

    templates_mtime: Optional[float] = None
    templates: list = field(default_factory=list)
    action_templates: Optional[list] = None
    # Felt colour bounds of the last verified table frame with a clean sample (table.remember_felt).
    felt_bounds: Optional[list] = None
    felt_fallback: bool = False

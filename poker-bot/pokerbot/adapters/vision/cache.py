"""Template data shared only within one recognition session."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class VisionCache:
    """One current card-template set and one badge-template set per run."""

    templates_mtime: Optional[float] = None
    templates: list = field(default_factory=list)
    action_templates: Optional[list] = None
    # The last history frame had a covered felt sample (observations.observe_history logs changes).
    felt_covered: bool = False

#!/usr/bin/env python3
from __future__ import annotations

from typing import Mapping

try:
    from scripts.policy_anchor_disclosure_referee import SLR_MODES
except ImportError:
    from policy_anchor_disclosure_referee import SLR_MODES


def resolve_from_stages(stages: Mapping[str, Mapping]) -> bool:
    return any(
        (stage.get("skill") == "deep-research")
        and (stage.get("mode") in SLR_MODES)
        for stage in stages.values()
    )


def emit(
    stages: Mapping[str, Mapping],
    incoming_slr_lineage: bool | None = None,
) -> bool:
    return bool(incoming_slr_lineage) or resolve_from_stages(stages)

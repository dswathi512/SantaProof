"""Lexicographic ranking of evaluated recovery candidates.

Comparison key (lower is better), strictly in priority order:

  1. privacy risk ordinal        (LOW < MEDIUM < HIGH)
  2. purchase disruption         (max ordinal, then sum of ordinals)
  3. changed_count               (fewer assignment changes)
  4. compatible reuse count      (more gift-compatible reuses, negated)
  5. seeded random tie-break     (reproducible when seed is provided)

This is NOT a weighted sum: a candidate with lower privacy risk always
beats one with higher risk regardless of stability, and lower purchase
disruption always beats higher disruption when privacy ties. Validity is
a hard precondition — invalid candidates never reach the ranker.
"""

from __future__ import annotations

import random

from models import PrivacyRisk, PurchaseDisruption

from .internal import EvaluatedPlan

_RISK_ORDER = {
    PrivacyRisk.LOW: 0,
    PrivacyRisk.MEDIUM: 1,
    PrivacyRisk.HIGH: 2,
}
_DISRUPTION_ORDER = {
    PurchaseDisruption.NONE: 0,
    PurchaseDisruption.LOW: 1,
    PurchaseDisruption.MEDIUM: 2,
    PurchaseDisruption.HIGH: 3,
}


def rank_candidates(
    candidates: list[EvaluatedPlan],
    *,
    seed: int | None = None,
) -> list[EvaluatedPlan]:
    """Return candidates sorted best-first by the lexicographic key."""
    rng = random.Random(seed)
    decorated = [
        (_rank_key(candidate, rng.random()), index, candidate)
        for index, candidate in enumerate(candidates)
    ]
    decorated.sort(key=lambda item: (item[0], item[1]))
    return [candidate for _, _, candidate in decorated]


def _rank_key(candidate: EvaluatedPlan, tie_break: float) -> tuple:
    ordinals = [
        _DISRUPTION_ORDER[assessment.disruption]
        for _, assessment in candidate.gifts
    ]
    return (
        _RISK_ORDER[candidate.privacy.risk],
        max(ordinals) if ordinals else 0,
        sum(ordinals),
        candidate.changed_count,
        -candidate.compatible_reuse_count,
        tie_break,
    )

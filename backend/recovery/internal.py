"""Internal recovery data structures.

These types carry the private assignment mapping and per-candidate
assessments inside the engine. They must NEVER be serialized into
organizer-facing ``RecoveryResult`` payloads.
"""

from __future__ import annotations

from dataclasses import dataclass

from models import Assignment, PrivacyRisk, PurchaseDisruption

from .candidate_generator import CandidateMapping
from .gift_evaluator import GiftAssessment
from .privacy_evaluator import PrivacyAssessment


@dataclass(frozen=True)
class EvaluatedPlan:
    """A candidate mapping plus its privacy and gift assessments."""

    mapping: CandidateMapping
    privacy: PrivacyAssessment
    gifts: tuple[tuple[str, GiftAssessment], ...]  # (giver_id, assessment)
    changed_count: int
    compatible_reuse_count: int


@dataclass(frozen=True)
class RecoveryPlan:
    """A fully evaluated, independently validated recovery plan.

    Internal structure — contains the private mapping. Convert to
    ``RecoveryResult`` for organizer-facing output.
    """

    exchange_id: str
    generation: int
    mapping: CandidateMapping
    assignments: tuple[Assignment, ...]
    changed_count: int
    privacy_risk: PrivacyRisk
    purchase_disruption: PurchaseDisruption
    gift_issues: tuple[str, ...]
    privacy_exceptions: tuple[str, ...]
    requires_organizer_approval: bool

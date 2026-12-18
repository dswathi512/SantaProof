"""SantaProof dropout recovery engine.

Pure Python — no AWS, no persistence, no notifications. Produces either a
validated internal ``RecoveryPlan`` (private mapping) or a safe organizer-
facing ``RecoveryResult``.
"""

from .candidate_generator import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_MAX_SEARCH_NODES,
    CandidateMapping,
    CandidateSearchResult,
    generate_candidates,
)
from .context_builder import RecoveryContext, build_recovery_context
from .gift_evaluator import GiftAssessment, evaluate_gift
from .internal import EvaluatedPlan, RecoveryPlan
from .privacy_evaluator import PrivacyAssessment, evaluate_candidate
from .recovery_engine import plan_recovery, recover
from .recovery_validator import validate_recovery_plan
from .solution_ranker import rank_candidates

__all__ = [
    "DEFAULT_MAX_CANDIDATES",
    "DEFAULT_MAX_SEARCH_NODES",
    "CandidateMapping",
    "CandidateSearchResult",
    "EvaluatedPlan",
    "GiftAssessment",
    "PrivacyAssessment",
    "RecoveryContext",
    "RecoveryPlan",
    "build_recovery_context",
    "evaluate_candidate",
    "evaluate_gift",
    "generate_candidates",
    "plan_recovery",
    "rank_candidates",
    "recover",
    "validate_recovery_plan",
]

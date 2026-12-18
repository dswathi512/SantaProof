"""Unified dropout recovery engine.

Coordinates: context building -> bounded candidate generation -> privacy
evaluation -> gift evaluation -> lexicographic ranking -> independent
validation -> safe structured result.

Public surface:
  - ``recover(...)``     -> organizer-safe ``RecoveryResult`` (no mapping)
  - ``plan_recovery(...)`` -> internal ``RecoveryPlan`` carrying the
    private mapping for tests and later service-layer use.

Failure semantics:
  - ``NO_VALID_PLAN`` only when infeasibility is PROVEN (exhausted search,
    zero candidates).
  - ``FAILED`` when a bounded search ends without candidates (infeasibility
    NOT proven) or when independent validation rejects the plan.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from matching.errors import InvalidMatchingError
from models import (
    Assignment,
    GiftProgress,
    Participant,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryResult,
    RecoveryStatus,
    Restriction,
)

from .candidate_generator import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_MAX_SEARCH_NODES,
    CandidateMapping,
    generate_candidates,
)
from .context_builder import RecoveryContext, build_recovery_context
from .gift_evaluator import evaluate_gift
from .internal import EvaluatedPlan, RecoveryPlan
from .privacy_evaluator import evaluate_candidate
from .recovery_validator import validate_recovery_plan
from .solution_ranker import rank_candidates

_DISRUPTION_ORDER = {
    PurchaseDisruption.NONE: 0,
    PurchaseDisruption.LOW: 1,
    PurchaseDisruption.MEDIUM: 2,
    PurchaseDisruption.HIGH: 3,
}


class _RecoveryFailed(Exception):
    """Internal carrier for a safe failure ``RecoveryResult``."""

    def __init__(self, result: RecoveryResult) -> None:
        super().__init__(result.status.value)
        self.result = result


def recover(
    *,
    exchange_id: str,
    participants: Iterable[Participant],
    assignments: Iterable[Assignment],
    restrictions: Iterable[Restriction] = (),
    dropped_participant_id: str,
    gift_progress: Iterable[GiftProgress] = (),
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    max_search_nodes: int = DEFAULT_MAX_SEARCH_NODES,
    seed: int | None = None,
    exchange_version: int | None = None,
) -> RecoveryResult:
    """Run dropout recovery and return an organizer-safe result.

    The returned ``RecoveryResult`` never contains the assignment mapping.
    """
    try:
        plan = plan_recovery(
            exchange_id=exchange_id,
            participants=participants,
            assignments=assignments,
            restrictions=restrictions,
            dropped_participant_id=dropped_participant_id,
            gift_progress=gift_progress,
            max_candidates=max_candidates,
            max_search_nodes=max_search_nodes,
            seed=seed,
            exchange_version=exchange_version,
        )
    except _RecoveryFailed as failure:
        return failure.result

    status = (
        RecoveryStatus.REQUIRES_APPROVAL
        if plan.requires_organizer_approval
        else RecoveryStatus.SUCCESS
    )
    return RecoveryResult(
        status=status,
        generation=plan.generation,
        privacy_risk=plan.privacy_risk,
        purchase_disruption=plan.purchase_disruption,
        changed_count=plan.changed_count,
        gift_issues=list(plan.gift_issues),
        privacy_exceptions=list(plan.privacy_exceptions),
        requires_organizer_approval=plan.requires_organizer_approval,
    )


def plan_recovery(
    *,
    exchange_id: str,
    participants: Iterable[Participant],
    assignments: Iterable[Assignment],
    restrictions: Iterable[Restriction] = (),
    dropped_participant_id: str,
    gift_progress: Iterable[GiftProgress] = (),
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    max_search_nodes: int = DEFAULT_MAX_SEARCH_NODES,
    seed: int | None = None,
    exchange_version: int | None = None,
) -> RecoveryPlan:
    """Run recovery and return the internal plan (contains the mapping).

    Raises ``_RecoveryFailed`` (carrying a safe ``RecoveryResult``) on
    infeasibility, truncated search, or validation failure. Input/domain
    errors (``TypeError``/``ValueError``) propagate unchanged.
    """
    context = build_recovery_context(
        exchange_id=exchange_id,
        participants=participants,
        assignments=assignments,
        restrictions=restrictions,
        dropped_participant_id=dropped_participant_id,
        gift_progress=gift_progress,
        exchange_version=exchange_version,
    )

    search = generate_candidates(
        context,
        max_candidates=max_candidates,
        max_search_nodes=max_search_nodes,
        seed=seed,
    )

    if search.proven_infeasible:
        raise _RecoveryFailed(
            _failure_result(
                RecoveryStatus.NO_VALID_PLAN,
                context.next_generation,
                "no valid reassignment exists under current exchange constraints",
            )
        )
    if not search.candidates:
        raise _RecoveryFailed(
            _failure_result(
                RecoveryStatus.FAILED,
                context.next_generation,
                "search budget exhausted before a plan could be confirmed; "
                "infeasibility not proven",
            )
        )

    evaluated = _evaluate_candidates(context, search.candidates, search.exhausted)
    best = rank_candidates(evaluated, seed=seed)[0]
    plan = _build_plan(context, best, search_truncated=search.truncated)

    try:
        validate_recovery_plan(plan, context)
    except InvalidMatchingError:
        raise _RecoveryFailed(
            _failure_result(
                RecoveryStatus.FAILED,
                context.next_generation,
                "recovery plan failed independent validation",
            )
        ) from None

    return plan


def _evaluate_candidates(
    context: RecoveryContext,
    candidates: tuple[CandidateMapping, ...],
    search_exhausted: bool,
) -> list[EvaluatedPlan]:
    evaluated: list[EvaluatedPlan] = []
    for candidate in candidates:
        mapping = dict(candidate)
        changed = {
            giver: recipient
            for giver, recipient in mapping.items()
            if context.previous_mapping.get(giver) != recipient
        }
        privacy = evaluate_candidate(
            candidate, context, candidates, search_exhausted=search_exhausted
        )
        gifts = tuple(
            (
                giver,
                evaluate_gift(
                    context.gift_progress.get(giver),
                    recipient_changed=giver in changed,
                ),
            )
            for giver in sorted(changed)
        )
        evaluated.append(
            EvaluatedPlan(
                mapping=candidate,
                privacy=privacy,
                gifts=gifts,
                changed_count=len(changed),
                compatible_reuse_count=sum(
                    1 for _, assessment in gifts if assessment.reusable is True
                ),
            )
        )
    return evaluated


def _build_plan(
    context: RecoveryContext,
    best: EvaluatedPlan,
    *,
    search_truncated: bool,
) -> RecoveryPlan:
    created_at = datetime.now(UTC)
    assignments = tuple(
        Assignment(
            exchange_id=context.exchange_id,
            giver_id=giver,
            recipient_id=recipient,
            generation=context.next_generation,
            created_at=created_at,
        )
        for giver, recipient in best.mapping
    )

    gift_issues: list[str] = []
    high = sum(
        1 for _, a in best.gifts if a.disruption is PurchaseDisruption.HIGH
    )
    unknown_state = sum(
        1
        for _, a in best.gifts
        if "gift_progress_not_reported" in a.indicators
    )
    medium = sum(
        1
        for _, a in best.gifts
        if a.disruption is PurchaseDisruption.MEDIUM
        and "gift_progress_not_reported" not in a.indicators
    )
    if high:
        gift_issues.append(
            f"{high} purchased gift(s) flagged non-transferable or personalized"
        )
    if unknown_state:
        gift_issues.append(
            f"gift status unknown for {unknown_state} changed participant(s)"
        )
    if medium:
        gift_issues.append(f"{medium} gift(s) with moderate purchase disruption")

    disruption = PurchaseDisruption.NONE
    for _, assessment in best.gifts:
        if _DISRUPTION_ORDER[assessment.disruption] > _DISRUPTION_ORDER[disruption]:
            disruption = assessment.disruption

    # Approval is required when a gift needs review, when inference risk is
    # HIGH, or when the candidate pool was truncated — an incomplete search
    # cannot prove the selected plan is best across the full matching space.
    # Truncation is disclosed via the 'candidate_pool_truncated' privacy
    # exception carried into the result.
    requires_approval = (
        any(a.approval_required for _, a in best.gifts)
        or best.privacy.risk is PrivacyRisk.HIGH
        or search_truncated
    )

    return RecoveryPlan(
        exchange_id=context.exchange_id,
        generation=context.next_generation,
        mapping=best.mapping,
        assignments=assignments,
        changed_count=best.changed_count,
        privacy_risk=best.privacy.risk,
        purchase_disruption=disruption,
        gift_issues=tuple(gift_issues),
        privacy_exceptions=best.privacy.indicators,
        requires_organizer_approval=requires_approval,
    )


def _failure_result(
    status: RecoveryStatus, generation: int, explanation: str
) -> RecoveryResult:
    """Safe organizer-facing failure — no participant or mapping data."""
    return RecoveryResult(
        status=status,
        generation=generation,
        privacy_risk=PrivacyRisk.LOW,
        purchase_disruption=PurchaseDisruption.NONE,
        changed_count=0,
        gift_issues=[explanation],
        privacy_exceptions=[],
        requires_organizer_approval=False,
    )

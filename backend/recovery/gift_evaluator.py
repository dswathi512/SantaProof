"""Purchase-aware gift evaluation for recovery candidates.

Uses the existing ``GiftProgress`` domain model. Key rule: PURCHASED does
NOT imply transferable or compatible — transferability, category and
personalization metadata are evaluated independently, and missing
metadata is treated conservatively (never as proof of compatibility).

Only givers whose recipient CHANGED are meaningfully disrupted; unchanged
gifts are reported as not applicable.
"""

from __future__ import annotations

from dataclasses import dataclass

from models import GiftProgress, GiftStatus, GiftTransferability, PurchaseDisruption


@dataclass(frozen=True)
class GiftAssessment:
    disruption: PurchaseDisruption
    compatibility: str  # see _compatibility() docstring
    reusable: bool | None  # None = unknown / conditional
    approval_required: bool
    explanation: str
    indicators: tuple[str, ...]


def evaluate_gift(
    gift: GiftProgress | None,
    *,
    recipient_changed: bool,
) -> GiftAssessment:
    """Assess disruption if ``gift``'s recipient changed.

    ``gift=None`` means no ``GiftProgress`` record was supplied for this
    giver — the gift state is UNKNOWN (not proof of ``not_started`` and
    not proof of a purchase). Treated conservatively for ranking but
    reported distinctly from records-with-missing-metadata.
    """
    if not recipient_changed:
        return GiftAssessment(
            disruption=PurchaseDisruption.NONE,
            compatibility="not_applicable",
            reusable=True,
            approval_required=False,
            explanation="recipient unchanged; gift unaffected",
            indicators=(),
        )

    if gift is None:
        return GiftAssessment(
            disruption=PurchaseDisruption.MEDIUM,
            compatibility="unknown",
            reusable=None,
            approval_required=False,
            explanation="no gift progress record supplied; state unknown",
            indicators=("gift_progress_not_reported",),
        )

    indicators: list[str] = []

    if gift.status is GiftStatus.NOT_STARTED:
        return GiftAssessment(
            disruption=PurchaseDisruption.NONE,
            compatibility="not_applicable",
            reusable=True,
            approval_required=False,
            explanation="gift not started; no purchase to disrupt",
            indicators=(),
        )

    if gift.status is GiftStatus.PLANNING:
        return GiftAssessment(
            disruption=PurchaseDisruption.LOW,
            compatibility="conditional",
            reusable=None,
            approval_required=False,
            explanation="gift in planning stage; low disruption",
            indicators=("planning_stage",),
        )

    # PURCHASED or WRAPPED_READY
    if gift.status is GiftStatus.WRAPPED_READY:
        indicators.append("wrapped_ready")

    compatibility = _compatibility(gift)
    personalized = gift.personalized  # True / False / None (unknown)
    if personalized is True:
        indicators.append("personalized_gift")
    elif personalized is None:
        indicators.append("personalization_unknown")

    transferability = gift.transferability
    if transferability is None:
        transferability = GiftTransferability.SOMEWHAT
        indicators.append("unknown_transferability")

    if personalized is True or compatibility == "recipient_specific":
        return GiftAssessment(
            disruption=PurchaseDisruption.HIGH,
            compatibility="recipient_specific",
            reusable=False,
            approval_required=True,
            explanation="personalized purchased gift tied to previous recipient",
            indicators=tuple(indicators),
        )

    if transferability is GiftTransferability.NO:
        return GiftAssessment(
            disruption=PurchaseDisruption.HIGH,
            compatibility=compatibility,
            reusable=False,
            approval_required=True,
            explanation="purchased gift marked non-transferable",
            indicators=tuple(indicators),
        )

    if compatibility == "incompatible_category":
        return GiftAssessment(
            disruption=PurchaseDisruption.HIGH,
            compatibility=compatibility,
            reusable=False,
            approval_required=True,
            explanation="purchased gift category incompatible with new recipient",
            indicators=tuple(indicators),
        )

    # Personalization unknown: reuse can never be confirmed, so the plan
    # requires human confirmation. Uncertainty is MEDIUM disruption —
    # never silently downgraded to LOW.
    if personalized is None:
        return GiftAssessment(
            disruption=PurchaseDisruption.MEDIUM,
            compatibility=compatibility,
            reusable=None,
            approval_required=True,
            explanation="gift personalization unknown; reuse requires confirmation",
            indicators=tuple(indicators),
        )

    if transferability is GiftTransferability.YES:
        disruption = PurchaseDisruption.LOW
        reusable: bool | None = True
    else:  # SOMEWHAT — requires compatibility evaluation
        disruption = (
            PurchaseDisruption.LOW
            if compatibility == "compatible"
            else PurchaseDisruption.MEDIUM
        )
        reusable = True if compatibility == "compatible" else None
        indicators.append("somewhat_transferable")

    return GiftAssessment(
        disruption=disruption,
        compatibility=compatibility,
        reusable=reusable,
        approval_required=False,
        explanation=f"purchased gift, transferability={transferability.value}",
        indicators=tuple(indicators),
    )


def _compatibility(gift: GiftProgress) -> str:
    """Category compatibility signal from gift metadata alone.

    Returns one of:
      "recipient_specific"  — personalized for the previous recipient
      "compatible"          — gift category is listed as compatible
      "incompatible_category" — category explicitly outside compatible set
      "conditional"         — partial metadata only
      "unknown"             — no usable metadata (never proof of compatibility)
    """
    if gift.personalized is True:
        return "recipient_specific"
    compatible = gift.compatible_categories
    if compatible:
        if gift.category is not None and gift.category in compatible:
            return "compatible"
        if gift.category is not None and gift.category not in compatible:
            return "incompatible_category"
        return "conditional"
    return "unknown"

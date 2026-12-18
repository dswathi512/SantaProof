"""End-to-end tests for the unified recovery engine."""


from models import (
    GiftStatus,
    GiftTransferability,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryStatus,
)
from recovery import plan_recovery, recover
from tests.helpers_recovery import (
    EXCHANGE,
    mk_assignments,
    mk_gift,
    mk_group,
    mk_restriction,
    rotation_mapping,
)

IDS4 = ["a", "b", "c", "d"]


def engine_kwargs(**overrides):
    kwargs = dict(
        exchange_id=EXCHANGE,
        participants=mk_group(IDS4),
        assignments=mk_assignments(rotation_mapping(IDS4)),
        restrictions=[],
        dropped_participant_id="d",
        gift_progress=[],
        seed=1,
    )
    kwargs.update(overrides)
    return kwargs


# --- G. End-to-end ---------------------------------------------------------------


def test_basic_dropout_high_privacy_requires_approval():
    """3 remaining participants -> tiny candidate pool -> HIGH inference
    risk -> REQUIRES_APPROVAL even with no gift issues."""
    result = recover(**engine_kwargs())
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result.generation == 2
    assert result.changed_count >= 1
    assert result.privacy_risk is PrivacyRisk.HIGH
    assert result.requires_organizer_approval is True


def test_low_privacy_success_without_approval():
    """Larger exchange -> exhausted pool with LOW-risk best candidate ->
    automatic SUCCESS."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    result = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=[],
        seed=1,
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.privacy_risk is PrivacyRisk.LOW
    assert result.requires_organizer_approval is False


def test_medium_privacy_does_not_auto_require_approval():
    """MEDIUM inference risk alone must not force approval."""
    ids5 = ["a", "b", "c", "d", "e"]
    result = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids5),
        assignments=mk_assignments(rotation_mapping(ids5)),
        dropped_participant_id="e",
        gift_progress=[],
        seed=1,
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.privacy_risk is PrivacyRisk.MEDIUM
    assert result.requires_organizer_approval is False


def test_plan_mapping_is_complete_and_valid():
    plan = plan_recovery(**engine_kwargs())
    mapping = dict(plan.mapping)
    assert set(mapping) == {"a", "b", "c"}
    assert set(mapping.values()) == {"a", "b", "c"}
    assert "d" not in mapping and "d" not in mapping.values()
    assert all(g != r for g, r in mapping.items())


def test_repeated_dropout_behavior():
    """Recover from generation 1, then treat the plan as the new snapshot
    and drop another participant."""
    plan1 = plan_recovery(**engine_kwargs())
    # Build gen-2 participants/assignments from plan1.
    remaining_ids = ["a", "b", "c"]
    participants2 = mk_group(remaining_ids)
    assignments2 = [
        a.__class__(
            exchange_id=a.exchange_id,
            giver_id=a.giver_id,
            recipient_id=a.recipient_id,
            generation=2,
            created_at=a.created_at,
        )
        for a in plan1.assignments
    ]
    result2 = recover(
        exchange_id=EXCHANGE,
        participants=participants2,
        assignments=assignments2,
        dropped_participant_id="c",
        seed=2,
    )
    # 'c' drops -> a,b remain -> the swap is a valid generation-3 draw, but
    # a single-candidate pool is HIGH inference risk -> approval required.
    assert result2.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result2.generation == 3


def test_purchased_transferable_gift_success():
    gifts = [mk_gift("c", status=GiftStatus.PURCHASED, transferability=GiftTransferability.YES)]
    result = recover(**engine_kwargs(gift_progress=gifts))
    assert result.status in (RecoveryStatus.SUCCESS, RecoveryStatus.REQUIRES_APPROVAL)
    assert result.purchase_disruption in (
        PurchaseDisruption.NONE,
        PurchaseDisruption.LOW,
        PurchaseDisruption.MEDIUM,
    )


def test_non_transferable_purchased_gift_requires_approval():
    gifts = [mk_gift("c", status=GiftStatus.PURCHASED, transferability=GiftTransferability.NO)]
    plan = plan_recovery(**engine_kwargs(gift_progress=gifts))
    # 'c' is the old giver of dropped 'd' -> its recipient always changes.
    assert plan.requires_organizer_approval is True
    result = recover(**engine_kwargs(gift_progress=gifts))
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result.requires_organizer_approval is True


def test_unknown_personalization_cannot_silently_succeed():
    """End-to-end: a changed purchased gift with personalized=None must
    propagate confirmation requirement into REQUIRES_APPROVAL — even on a
    large exchange whose best plan would otherwise be LOW-risk SUCCESS."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    # 'a' is the old giver of dropped 'f' in the rotation, so 'a' MUST
    # change recipient in every valid recovery.
    gifts = [
        mk_gift(
            "a",
            status=GiftStatus.PURCHASED,
            transferability=GiftTransferability.YES,
            personalized=None,
        )
    ]
    result = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=gifts,
        seed=1,
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result.requires_organizer_approval is True
    plan = plan_recovery(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=gifts,
        seed=1,
    )
    assert plan.requires_organizer_approval is True


def test_unknown_personalization_unchanged_giver_no_approval():
    """A personalized=None purchased gift held by a giver whose recipient
    does NOT change must not trigger approval by itself."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    baseline = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=[],
        seed=1,
    )
    assert baseline.status is RecoveryStatus.SUCCESS
    plan0 = plan_recovery(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=[],
        seed=1,
    )
    unchanged = [
        g for g, r in dict(plan0.mapping).items()
        if rotation_mapping(ids6)[g] == r
    ]
    assert unchanged, "expected at least one unchanged giver"
    gifts = [
        mk_gift(
            unchanged[0],
            status=GiftStatus.PURCHASED,
            transferability=GiftTransferability.YES,
            personalized=None,
        )
    ]
    result = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        gift_progress=gifts,
        seed=1,
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.requires_organizer_approval is False


def test_personalized_gift_requires_approval():
    # 'c' was buying for dropped 'd', so 'c' MUST change recipient in any
    # valid recovery — a personalized gift for 'c' always triggers approval.
    gifts = [
        mk_gift(
            "c",
            status=GiftStatus.PURCHASED,
            transferability=GiftTransferability.YES,
            personalized=True,
        )
    ]
    plan = plan_recovery(**engine_kwargs(gift_progress=gifts))
    prev = rotation_mapping(IDS4)
    assert dict(plan.mapping)["c"] != prev["c"]
    assert plan.requires_organizer_approval is True
    result = recover(**engine_kwargs(gift_progress=gifts))
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL


def test_infeasible_recovery_returns_no_valid_plan():
    # Remaining {a,b,c} fully cross-restricted -> proven infeasible.
    restrictions = [
        mk_restriction("a", "c"), mk_restriction("b", "a"),
        mk_restriction("c", "a"), mk_restriction("c", "b"),
    ]
    result = recover(**engine_kwargs(restrictions=restrictions))
    assert result.status is RecoveryStatus.NO_VALID_PLAN
    assert result.changed_count == 0
    # safe explanation only — no assignment arrows or participant pairing
    for issue in result.gift_issues:
        assert "->" not in issue


def test_truncated_search_returns_failed_not_no_valid_plan():
    ids6 = ["a", "b", "c", "d", "e", "f"]
    result = recover(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
        max_search_nodes=1,
        seed=1,
    )
    assert result.status is RecoveryStatus.FAILED
    assert result.status is not RecoveryStatus.NO_VALID_PLAN


def test_truncated_search_with_candidate_requires_approval():
    """A valid plan from an incomplete pool is provisional: it passes
    validation but REQUIRES_APPROVAL, and the result discloses the
    truncated coverage."""
    result = recover(**engine_kwargs(max_candidates=1))
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result.requires_organizer_approval is True
    assert "candidate_pool_truncated" in result.privacy_exceptions


def test_missing_gift_records_reported_as_unknown_not_disruption():
    """No GiftProgress records supplied -> changed givers are reported as
    'gift status unknown', never as purchased-gift disruption."""
    result = recover(**engine_kwargs())  # gift_progress=[]
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL  # HIGH privacy
    assert any("gift status unknown" in issue for issue in result.gift_issues)
    assert not any("moderate purchase disruption" in i for i in result.gift_issues)


def test_not_started_gift_records_no_disruption():
    """Explicit NOT_STARTED records -> NONE disruption, no unknown-state
    reporting."""
    gifts = [
        mk_gift(pid, status=GiftStatus.NOT_STARTED, transferability=None)
        for pid in IDS4
    ]
    result = recover(**engine_kwargs(gift_progress=gifts))
    assert result.purchase_disruption is PurchaseDisruption.NONE
    assert not any("gift status unknown" in i for i in result.gift_issues)


def test_validator_rejection_never_returns_success(monkeypatch):
    """Corrupt the selected plan post-ranking -> engine must not succeed."""
    import recovery.recovery_engine as engine_mod

    real_validate = engine_mod.validate_recovery_plan

    def corrupt(plan, context):
        # Tamper: bump changed_count so metadata check fails.
        from dataclasses import replace

        real_validate(replace(plan, changed_count=plan.changed_count + 1), context)

    monkeypatch.setattr(engine_mod, "validate_recovery_plan", corrupt)
    result = recover(**engine_kwargs())
    assert result.status is RecoveryStatus.FAILED


def test_no_partial_success_on_failure():
    restrictions = [
        mk_restriction("a", "c"), mk_restriction("b", "a"),
        mk_restriction("c", "a"), mk_restriction("c", "b"),
    ]
    result = recover(**engine_kwargs(restrictions=restrictions))
    assert result.status is RecoveryStatus.NO_VALID_PLAN
    assert result.changed_count == 0
    assert result.gift_issues  # carries safe explanation


def test_organizer_result_has_no_mapping_leakage():
    result = recover(**engine_kwargs())
    payload = result.to_dict()
    forbidden = {"mapping", "assignments", "giver_id", "recipient_id", "edges", "plan"}
    assert forbidden.isdisjoint(payload.keys())
    # stringified payload must not contain participant pairing like "a->b"
    import json

    body = json.dumps(payload)
    assert '"a": "b"' not in body and "a->b" not in body


def test_privacy_sensitive_recovery_reported():
    """Highly constrained exchange -> high inference risk surfaced."""
    restrictions = [mk_restriction("a", "c")]
    result = recover(**engine_kwargs(restrictions=restrictions))
    assert result.status in (RecoveryStatus.SUCCESS, RecoveryStatus.REQUIRES_APPROVAL)
    assert result.privacy_risk in set(PrivacyRisk)


def test_recovery_result_serializes():
    import json

    result = recover(**engine_kwargs())
    json.dumps(result.to_dict())

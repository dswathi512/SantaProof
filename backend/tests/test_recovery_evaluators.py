"""Tests for privacy evaluator, gift evaluator, ranker, and recovery validator."""

import pytest

from matching import InvalidMatchingError
from models import (
    Assignment,
    GiftStatus,
    GiftTransferability,
    PrivacyRisk,
    PurchaseDisruption,
)
from recovery import (
    EvaluatedPlan,
    RecoveryPlan,
    build_recovery_context,
    evaluate_candidate,
    evaluate_gift,
    rank_candidates,
    validate_recovery_plan,
)
from recovery.candidate_generator import CandidateMapping
from tests.helpers_recovery import (
    EXCHANGE,
    NOW,
    mk_assignments,
    mk_gift,
    mk_group,
    mk_restriction,
    rotation_mapping,
)

IDS4 = ["a", "b", "c", "d"]


def make_context(**overrides):
    kwargs = dict(
        exchange_id=EXCHANGE,
        participants=mk_group(IDS4),
        assignments=mk_assignments(rotation_mapping(IDS4)),
        restrictions=[],
        dropped_participant_id="d",
        gift_progress=[],
    )
    kwargs.update(overrides)
    return build_recovery_context(**kwargs)


def cm(pairs: dict[str, str]) -> CandidateMapping:
    return tuple(sorted(pairs.items()))


# --- C. Privacy evaluation -----------------------------------------------------


def test_privacy_one_alternative_is_high():
    context = make_context()
    candidate = cm({"a": "b", "b": "c", "c": "a"})  # direct substitution c->a? check
    # prev: a->b,b->c,c->d,d->a. candidate a->b,b->c,c->a: changed = {c:a}
    # old_giver of d is c, old_recipient of d is a -> direct substitution.
    pool = (candidate,)
    assessment = evaluate_candidate(candidate, context, pool, search_exhausted=True)
    assert assessment.risk is PrivacyRisk.HIGH
    assert "direct_substitution_pattern" in assessment.indicators


def test_privacy_two_alternatives_but_inferable_target_is_high():
    """Observer-consistent candidates can fix ANOTHER participant's
    recipient — global alternative count alone is not the metric."""
    ids5 = ["a", "b", "c", "d", "e"]
    context5 = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids5),
        assignments=mk_assignments(rotation_mapping(ids5)),
        dropped_participant_id="e",
    )
    # Every observer still has exactly 2 consistent candidates, but inside
    # those pairs several targets have only ONE possible recipient.
    pool = (
        cm({"a": "c", "b": "d", "c": "a", "d": "b"}),
        cm({"a": "d", "b": "c", "c": "a", "d": "b"}),
        cm({"a": "c", "b": "d", "c": "b", "d": "a"}),
        cm({"a": "d", "b": "c", "c": "b", "d": "a"}),
    )
    assessment = evaluate_candidate(pool[0], context5, pool, search_exhausted=True)
    assert assessment.min_plausible_alternatives == 2
    assert assessment.risk is PrivacyRisk.HIGH
    assert "uniquely_inferable_assignment" in assessment.indicators


def test_privacy_three_candidates_one_recipient_for_target_high():
    """Audit example: 3+ global candidates, but target Charlie's recipient
    is identical across the observer's consistent set -> HIGH."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    # Observer 'a' always gets 'b'; target 'c' always gets 'd' across all
    # of a's consistent candidates (the 4 fixed-edge completions), plus
    # distractor candidates where 'a' gets other recipients.
    completions = [
        {"b": "a", "d": "e", "e": "c"},
        {"b": "c", "d": "e", "e": "a"},
        {"b": "e", "d": "a", "e": "c"},
        {"b": "e", "d": "c", "e": "a"},
    ]
    pool_maps = []
    for comp in completions:
        m = {"a": "b", "c": "d"}
        m.update(comp)
        pool_maps.append(cm(m))
    extras = [
        {"a": "c", "b": "a", "c": "e", "d": "b", "e": "d"},
        {"a": "d", "b": "e", "c": "a", "d": "b", "e": "c"},
        {"a": "e", "b": "d", "c": "a", "d": "c", "e": "b"},
    ]
    pool_maps += [cm(e) for e in extras]
    assessment = evaluate_candidate(pool_maps[0], context, tuple(pool_maps), search_exhausted=True)
    assert assessment.risk is PrivacyRisk.HIGH
    assert "uniquely_inferable_assignment" in assessment.indicators


def test_privacy_two_candidates_identical_target_recipient_high():
    """Two global candidates; one target's recipient is identical in both
    -> uniquely inferable -> HIGH."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    e1 = cm({"a": "b", "b": "c", "c": "d", "d": "e", "e": "a"})
    e2 = cm({"a": "b", "b": "d", "c": "e", "d": "c", "e": "a"})
    # For observer 'a' (recipient 'b' in both), target 'e' is always 'a'.
    assessment = evaluate_candidate(e1, context, (e1, e2), search_exhausted=True)
    assert assessment.risk is PrivacyRisk.HIGH
    assert "uniquely_inferable_assignment" in assessment.indicators


def test_privacy_medium_when_target_has_two_recipient_options():
    """Worst observer-target pair has exactly 2 distinct recipients and no
    pair has 1 -> MEDIUM (found via the real generator on a larger pool)."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    from recovery import generate_candidates

    search = generate_candidates(context, seed=1)
    mediums = [
        evaluate_candidate(c, context, search.candidates, search_exhausted=True)
        for c in search.candidates
    ]
    assert any(a.risk is PrivacyRisk.MEDIUM for a in mediums)
    assert not any(
        "uniquely_inferable_assignment" in a.indicators for a in mediums
        if a.risk is PrivacyRisk.MEDIUM
    )


def test_privacy_low_when_targets_have_three_plus_options():
    """Some candidates leave every target with >=3 possible recipients."""
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    from recovery import generate_candidates

    search = generate_candidates(context, seed=1)
    lows = [
        evaluate_candidate(c, context, search.candidates, search_exhausted=True)
        for c in search.candidates
        if evaluate_candidate(c, context, search.candidates, search_exhausted=True).risk
        is PrivacyRisk.LOW
    ]
    assert lows, "expected at least one LOW-risk candidate in the pool"


def test_privacy_three_or_more_alternatives_lower_risk():
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    # Build a pool where candidate X gives every observer >=3 options:
    # use generated candidates from the real generator for realism.
    from recovery import generate_candidates

    search = generate_candidates(context, seed=1)
    assert len(search.candidates) >= 3
    # Find a candidate whose min observer consistency is >=3.
    best = None
    for cand in search.candidates:
        a = evaluate_candidate(cand, context, search.candidates, search_exhausted=search.exhausted)
        if a.min_plausible_alternatives >= 3:
            best = a
            break
    assert best is not None, "expected a candidate with >=3 plausible alternatives"
    # >=3 alternatives gives a lower heuristic risk; escalation indicators
    # (e.g. short_obvious_chain) may raise it one level but never to HIGH
    # solely on alternative count.
    assert best.risk in (PrivacyRisk.LOW, PrivacyRisk.MEDIUM)


def test_privacy_different_candidates_different_risk():
    ids6 = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids6),
        assignments=mk_assignments(rotation_mapping(ids6)),
        dropped_participant_id="f",
    )
    from recovery import generate_candidates

    search = generate_candidates(context, seed=7)
    risks = {
        evaluate_candidate(c, context, search.candidates, search_exhausted=True).risk
        for c in search.candidates
    }
    assert len(risks) > 1, f"expected varied risk, got {risks}"


def test_privacy_forced_assignment_escalates():
    # Remaining {a,b,c}: forbid a->c so 'a' has only one eligible recipient.
    restrictions = [mk_restriction("a", "c")]
    context = make_context(restrictions=restrictions)
    from recovery import generate_candidates

    search = generate_candidates(context, seed=1)
    candidate = search.candidates[0]
    assessment = evaluate_candidate(
        candidate, context, search.candidates, search_exhausted=search.exhausted
    )
    # a->c is forced (only eligible) -> indicator present
    assert "forced_assignments_present" in assessment.indicators


def test_privacy_truncated_pool_flags_limited_confidence():
    context = make_context()
    candidate = cm({"a": "b", "b": "c", "c": "a"})
    assessment = evaluate_candidate(candidate, context, (candidate,), search_exhausted=False)
    assert assessment.confidence == "limited"
    assert "candidate_pool_truncated" in assessment.indicators
    assert assessment.search_exhausted is False


def test_privacy_no_anonymity_guarantee_in_output():
    context = make_context()
    candidate = cm({"a": "b", "b": "c", "c": "a"})
    assessment = evaluate_candidate(candidate, context, (candidate,), search_exhausted=True)
    # Assessment is a heuristic: fields are indicators, not proofs.
    assert assessment.risk in set(PrivacyRisk)
    assert isinstance(assessment.explanation, str)


# --- D. Gift evaluation ---------------------------------------------------------


def test_gift_not_started_no_disruption():
    gift = mk_gift("a", status=GiftStatus.NOT_STARTED, transferability=None)
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.NONE
    assert a.approval_required is False


def test_gift_planning_low_disruption():
    gift = mk_gift("a", status=GiftStatus.PLANNING, transferability=None)
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.LOW


def test_gift_purchased_transferable_favorable():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        personalized=False,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.LOW
    assert a.reusable is True
    assert a.approval_required is False


def test_gift_purchased_somewhat_compatible():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.SOMEWHAT,
        category="books",
        compatible_categories=["books", "games"],
        personalized=False,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.LOW
    assert a.compatibility == "compatible"


def test_gift_purchased_somewhat_unknown_medium():
    gift = mk_gift("a", status=GiftStatus.PURCHASED, transferability=GiftTransferability.SOMEWHAT)
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.MEDIUM
    assert a.reusable is None


def test_gift_purchased_non_transferable_high():
    gift = mk_gift("a", status=GiftStatus.PURCHASED, transferability=GiftTransferability.NO)
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.HIGH
    assert a.reusable is False
    assert a.approval_required is True


def test_gift_personalized_high():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        personalized=True,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.HIGH
    assert a.approval_required is True
    assert "personalized_gift" in a.indicators


def test_gift_compatible_category():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.SOMEWHAT,
        category="books",
        compatible_categories=["books"],
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.compatibility == "compatible"


def test_gift_incompatible_category():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        category="fragile-art",
        compatible_categories=["books"],
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.compatibility == "incompatible_category"
    assert a.disruption is PurchaseDisruption.HIGH
    assert a.approval_required is True


def test_gift_missing_metadata_conservative():
    """No GiftProgress record -> unknown state, conservative MEDIUM,
    distinctly reported (never assumed not_started)."""
    a = evaluate_gift(None, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.MEDIUM
    assert a.compatibility == "unknown"
    assert a.reusable is None
    assert a.approval_required is False
    assert "gift_progress_not_reported" in a.indicators


def test_gift_record_with_missing_fields_stays_conservative():
    """A record that exists but lacks compatibility metadata is still
    treated conservatively — missing fields are never proof of
    compatibility."""
    gift = mk_gift("a", status=GiftStatus.PURCHASED, transferability=None)
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.MEDIUM
    assert "unknown_transferability" in a.indicators
    assert "gift_progress_not_reported" not in a.indicators


def test_gift_personalized_unknown_yes_requires_confirmation():
    """purchased + personalized=None + YES -> reuse unconfirmed:
    MEDIUM disruption, approval required, never reusable=True."""
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        personalized=None,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.MEDIUM
    assert a.reusable is None
    assert a.approval_required is True
    assert "personalization_unknown" in a.indicators


def test_gift_personalized_unknown_somewhat_requires_confirmation():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.SOMEWHAT,
        personalized=None,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.MEDIUM
    assert a.reusable is None
    assert a.approval_required is True
    assert "personalization_unknown" in a.indicators


def test_gift_personalized_unknown_no_is_not_reusable():
    """personalized=None + NO -> non-transferable dominates: HIGH, no reuse."""
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.NO,
        personalized=None,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.HIGH
    assert a.reusable is False
    assert a.approval_required is True


def test_gift_personalized_true_yes_is_recipient_specific():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        personalized=True,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.HIGH
    assert a.compatibility == "recipient_specific"
    assert a.reusable is False
    assert a.approval_required is True


def test_gift_personalized_false_yes_compatible_reusable():
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        category="books",
        compatible_categories=["books"],
        personalized=False,
    )
    a = evaluate_gift(gift, recipient_changed=True)
    assert a.disruption is PurchaseDisruption.LOW
    assert a.compatibility == "compatible"
    assert a.reusable is True
    assert a.approval_required is False
    assert "personalization_unknown" not in a.indicators


def test_gift_personalized_unknown_unchanged_recipient_no_approval():
    """Unknown personalization must not matter when the recipient did not
    change — the gift is unaffected."""
    gift = mk_gift(
        "a",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
        personalized=None,
    )
    a = evaluate_gift(gift, recipient_changed=False)
    assert a.disruption is PurchaseDisruption.NONE
    assert a.approval_required is False


def test_gift_missing_transferability_not_proof_of_compatibility():
    gift = mk_gift("a", status=GiftStatus.PURCHASED, transferability=None)
    a = evaluate_gift(gift, recipient_changed=True)
    assert "unknown_transferability" in a.indicators
    assert a.compatibility == "unknown"
    assert a.disruption is PurchaseDisruption.MEDIUM


def test_gift_unchanged_recipient_not_applicable():
    gift = mk_gift("a", status=GiftStatus.PURCHASED, transferability=GiftTransferability.NO)
    a = evaluate_gift(gift, recipient_changed=False)
    assert a.disruption is PurchaseDisruption.NONE
    assert a.compatibility == "not_applicable"


# --- E. Ranking -----------------------------------------------------------------


def make_evaluated(
    mapping: dict[str, str],
    *,
    risk: PrivacyRisk,
    disruptions: list[PurchaseDisruption],
    changed_count: int,
    reuse: int = 0,
) -> EvaluatedPlan:
    gifts = tuple(
        (f"g{i}", _fake_assessment(d)) for i, d in enumerate(disruptions)
    )
    return EvaluatedPlan(
        mapping=cm(mapping),
        privacy=_fake_privacy(risk),
        gifts=gifts,
        changed_count=changed_count,
        compatible_reuse_count=reuse,
    )


def _fake_privacy(risk):
    from recovery.privacy_evaluator import PrivacyAssessment

    return PrivacyAssessment(
        risk=risk,
        indicators=(),
        explanation="test",
        candidate_pool_size=1,
        min_plausible_alternatives=1,
        search_exhausted=True,
        confidence="high",
    )


def _fake_assessment(disruption):
    from recovery.gift_evaluator import GiftAssessment

    return GiftAssessment(
        disruption=disruption,
        compatibility="unknown",
        reusable=None,
        approval_required=disruption is PurchaseDisruption.HIGH,
        explanation="test",
        indicators=(),
    )


def test_rank_privacy_beats_stability():
    """Lower privacy risk wins even with MORE assignment changes."""
    low_risk_more_changes = make_evaluated(
        {"a": "b"}, risk=PrivacyRisk.LOW, disruptions=[], changed_count=5
    )
    high_risk_fewer_changes = make_evaluated(
        {"a": "c"}, risk=PrivacyRisk.HIGH, disruptions=[], changed_count=1
    )
    ranked = rank_candidates([high_risk_fewer_changes, low_risk_more_changes], seed=1)
    assert ranked[0] is low_risk_more_changes


def test_rank_disruption_beats_stability_when_privacy_ties():
    low_disruption_more_changes = make_evaluated(
        {"a": "b"},
        risk=PrivacyRisk.MEDIUM,
        disruptions=[PurchaseDisruption.NONE],
        changed_count=5,
    )
    high_disruption_fewer_changes = make_evaluated(
        {"a": "c"},
        risk=PrivacyRisk.MEDIUM,
        disruptions=[PurchaseDisruption.HIGH],
        changed_count=1,
    )
    ranked = rank_candidates(
        [high_disruption_fewer_changes, low_disruption_more_changes], seed=1
    )
    assert ranked[0] is low_disruption_more_changes


def test_rank_fewer_changes_after_higher_priorities_tie():
    fewer = make_evaluated(
        {"a": "b"}, risk=PrivacyRisk.LOW, disruptions=[], changed_count=2
    )
    more = make_evaluated(
        {"a": "c"}, risk=PrivacyRisk.LOW, disruptions=[], changed_count=4
    )
    ranked = rank_candidates([more, fewer], seed=1)
    assert ranked[0] is fewer


def test_rank_gift_compatibility_after_changes():
    compatible = make_evaluated(
        {"a": "b"},
        risk=PrivacyRisk.LOW,
        disruptions=[PurchaseDisruption.LOW],
        changed_count=2,
        reuse=1,
    )
    incompatible = make_evaluated(
        {"a": "c"},
        risk=PrivacyRisk.LOW,
        disruptions=[PurchaseDisruption.LOW],
        changed_count=2,
        reuse=0,
    )
    ranked = rank_candidates([incompatible, compatible], seed=1)
    assert ranked[0] is compatible


def test_rank_equivalent_candidates_reproducible_tiebreak():
    c1 = make_evaluated({"a": "b"}, risk=PrivacyRisk.LOW, disruptions=[], changed_count=1)
    c2 = make_evaluated({"a": "c"}, risk=PrivacyRisk.LOW, disruptions=[], changed_count=1)
    r1 = rank_candidates([c1, c2], seed=9)
    r2 = rank_candidates([c1, c2], seed=9)
    assert [c.mapping for c in r1] == [c.mapping for c in r2]
    # and unseeded still returns a permutation
    r3 = rank_candidates([c1, c2])
    assert len(r3) == 2


# --- F. Recovery validator -------------------------------------------------------


def make_plan(context, mapping, **overrides):
    assignments = tuple(
        Assignment(
            exchange_id=context.exchange_id,
            giver_id=g,
            recipient_id=r,
            generation=context.next_generation,
            created_at=NOW,
        )
        for g, r in mapping
    )
    kwargs = dict(
        exchange_id=context.exchange_id,
        generation=context.next_generation,
        mapping=mapping,
        assignments=assignments,
        changed_count=sum(
            1 for g, r in mapping if context.previous_mapping.get(g) != r
        ),
        privacy_risk=PrivacyRisk.LOW,
        purchase_disruption=PurchaseDisruption.NONE,
        gift_issues=(),
        privacy_exceptions=(),
        requires_organizer_approval=False,
    )
    kwargs.update(overrides)
    return RecoveryPlan(**kwargs)


def test_validator_accepts_valid_plan():
    context = make_context()
    mapping = cm({"a": "b", "b": "c", "c": "a"})
    plan = make_plan(context, mapping)
    validate_recovery_plan(plan, context)  # no raise


def test_validator_rejects_missing_giver():
    context = make_context()
    # only 2 assignments for 3 remaining participants
    mapping = cm({"a": "b", "b": "c"})
    plan = make_plan(context, mapping)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_duplicate_giver():
    context = make_context()
    mapping = (("a", "b"), ("a", "c"), ("b", "a"))
    plan = make_plan(context, mapping)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_duplicate_recipient():
    context = make_context()
    mapping = (("a", "b"), ("b", "a"), ("c", "a"))
    plan = make_plan(context, mapping)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_forbidden_assignment():
    restrictions = [mk_restriction("a", "c")]
    context = make_context(restrictions=restrictions)
    mapping = cm({"a": "c", "b": "a", "c": "b"})
    plan = make_plan(context, mapping)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_dropped_participant():
    context = make_context()
    mapping = cm({"a": "b", "b": "c", "c": "d"})  # 'd' is dropped
    plan = make_plan(context, mapping)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_wrong_exchange():
    context = make_context()
    mapping = cm({"a": "b", "b": "c", "c": "a"})
    plan = make_plan(context, mapping, exchange_id="other")
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_wrong_generation():
    context = make_context()
    mapping = cm({"a": "b", "b": "c", "c": "a"})
    plan = make_plan(context, mapping, generation=99)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_corrupted_changed_count():
    context = make_context()
    mapping = cm({"a": "b", "b": "c", "c": "a"})
    plan = make_plan(context, mapping, changed_count=99)
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)


def test_validator_rejects_partial_mapping():
    context = make_context()
    # full-size mapping object but assignments tuple truncated -> count mismatch
    mapping = cm({"a": "b", "b": "c", "c": "a"})
    plan = make_plan(context, mapping)
    plan = RecoveryPlan(
        **{**plan.__dict__, "assignments": plan.assignments[:2]}
    )
    with pytest.raises(InvalidMatchingError):
        validate_recovery_plan(plan, context)

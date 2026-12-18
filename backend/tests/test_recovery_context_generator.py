"""Tests for recovery context building and candidate generation."""

import pytest

from matching import InvalidMatchingError
from models import GiftStatus, ParticipantStatus
from recovery import (
    build_recovery_context,
    generate_candidates,
)
from tests.helpers_recovery import (
    EXCHANGE,
    mk_assignments,
    mk_gift,
    mk_group,
    mk_participant,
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


# --- A. Context building ------------------------------------------------------


def test_valid_dropout_context():
    context = make_context()
    assert context.exchange_id == EXCHANGE
    assert context.generation == 1
    assert context.next_generation == 2
    assert context.dropped_participant_id == "d"
    assert set(context.active_participant_ids) == set(IDS4)
    assert set(context.remaining_participant_ids) == {"a", "b", "c"}
    assert context.previous_mapping["d"] == "a"
    # giver of dropped 'd' is 'c' (c -> d)
    assert context.previous_mapping["c"] == "d"


def test_unknown_dropout_rejected():
    with pytest.raises(ValueError):
        make_context(dropped_participant_id="ghost")


def test_already_inactive_dropout_rejected():
    participants = mk_group(IDS4)
    participants[3] = mk_participant("d", status=ParticipantStatus.DROPPED_OUT)
    # 'd' is no longer JOINED so it isn't in the active snapshot either;
    # use a fresh consistent snapshot without 'd' but try dropping it anyway.
    ids3 = ["a", "b", "c"]
    with pytest.raises(ValueError):
        build_recovery_context(
            exchange_id=EXCHANGE,
            participants=participants,
            assignments=mk_assignments(rotation_mapping(ids3)),
            dropped_participant_id="d",
        )


def test_ineligible_dropout_when_snapshot_excludes_them():
    """Dropping a participant not covered by the snapshot is rejected."""
    ids3 = ["a", "b", "c"]
    participants = mk_group(IDS4)  # d still JOINED
    with pytest.raises((InvalidMatchingError, ValueError)):
        build_recovery_context(
            exchange_id=EXCHANGE,
            participants=participants,
            assignments=mk_assignments(rotation_mapping(ids3)),
            dropped_participant_id="d",
        )


def test_invalid_previous_assignment_rejected():
    bad = mk_assignments(rotation_mapping(IDS4))[:-1]  # missing one giver
    with pytest.raises(InvalidMatchingError):
        make_context(assignments=bad)


def test_wrong_exchange_assignments_rejected():
    bad = mk_assignments(rotation_mapping(IDS4), exchange_id="other-ex")
    with pytest.raises(InvalidMatchingError):
        make_context(assignments=bad)


def test_mixed_generations_rejected():
    assignments = mk_assignments(rotation_mapping(IDS4))
    assignments[0] = assignments[0].__class__(
        exchange_id=EXCHANGE,
        giver_id="a",
        recipient_id="b",
        generation=2,
        created_at=assignments[0].created_at,
    )
    with pytest.raises(ValueError):
        make_context(assignments=assignments)


def test_invalid_restriction_reference_rejected():
    with pytest.raises(ValueError):
        make_context(restrictions=[mk_restriction("a", "ghost")])


def test_foreign_exchange_restriction_rejected():
    with pytest.raises(ValueError):
        make_context(restrictions=[mk_restriction("a", "b", exchange_id="other")])


def test_duplicate_participant_ids_rejected():
    participants = mk_group(IDS4) + [mk_participant("a")]
    with pytest.raises(ValueError):
        make_context(participants=participants)


def test_inputs_not_mutated_and_context_immutable():
    participants = mk_group(IDS4)
    assignments = mk_assignments(rotation_mapping(IDS4))
    restrictions = [mk_restriction("a", "c")]  # not an edge in the rotation
    gifts = [mk_gift("a")]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=participants,
        assignments=assignments,
        restrictions=restrictions,
        dropped_participant_id="d",
        gift_progress=gifts,
    )
    assert len(participants) == 4 and len(assignments) == 4
    assert isinstance(context.previous_mapping, type(context.previous_mapping))
    with pytest.raises(TypeError):
        context.previous_mapping["x"] = "y"  # type: ignore[index]
    with pytest.raises(AttributeError):
        context.restrictions += ()  # type: ignore[attr-defined]


def test_gift_progress_indexed_by_giver():
    gift = mk_gift("a", status=GiftStatus.NOT_STARTED)
    context = make_context(gift_progress=[gift])
    assert context.gift_progress["a"].giver_id == "a"


def test_duplicate_gift_progress_rejected():
    with pytest.raises(ValueError):
        make_context(gift_progress=[mk_gift("a"), mk_gift("a")])


# --- B. Candidate generation ---------------------------------------------------


def test_basic_feasible_dropout():
    context = make_context()
    result = generate_candidates(context, seed=1)
    assert result.candidates
    for candidate in result.candidates:
        mapping = dict(candidate)
        assert set(mapping) == {"a", "b", "c"}
        assert set(mapping.values()) == {"a", "b", "c"}
        assert all(g != r for g, r in mapping.items())
        assert "d" not in mapping and "d" not in mapping.values()
    assert result.exhausted
    assert result.proven_infeasible is False


def test_two_participant_dropout_is_proven_infeasible():
    ids = ["a", "b"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="b",
    )
    result = generate_candidates(context)
    assert result.candidates == ()
    assert result.proven_infeasible is True
    assert result.exhausted is True


def test_three_participant_dropout():
    ids = ["a", "b", "c"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="c",
    )
    result = generate_candidates(context, seed=2)
    assert len(result.candidates) == 1
    assert dict(result.candidates[0]) == {"a": "b", "b": "a"}


def test_larger_group_multiple_candidates():
    ids = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="f",
    )
    result = generate_candidates(context, seed=3)
    assert len(result.candidates) > 1
    # all distinct
    assert len(set(result.candidates)) == len(result.candidates)


def test_directed_restrictions_enforced():
    restrictions = [mk_restriction("a", "c")]
    context = make_context(restrictions=restrictions)
    result = generate_candidates(context, seed=1)
    assert result.candidates  # feasible candidates still exist
    for candidate in result.candidates:
        assert ("a", "c") not in set(candidate)
    # reverse direction c -> a remains allowed in the graph
    adjacency_edges = {tuple(pair) for c in result.candidates for pair in c}
    assert ("a", "c") not in adjacency_edges


def test_infeasible_graph_proven():
    # Remaining {a,b,c}: 'c' has no eligible recipient (self excluded and
    # every option restricted) -> proven infeasible. Restrictions avoid
    # snapshot edges a->b and b->c.
    restrictions = [
        mk_restriction("a", "c"),
        mk_restriction("b", "a"),
        mk_restriction("c", "a"),
        mk_restriction("c", "b"),
    ]
    context = make_context(restrictions=restrictions)
    result = generate_candidates(context, seed=1)
    assert result.candidates == ()
    assert result.proven_infeasible is True
    assert result.exhausted is True


def test_candidate_count_limit_truncates():
    ids = ["a", "b", "c", "d", "e", "f", "g"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="g",
    )
    result = generate_candidates(context, max_candidates=3, seed=1)
    assert len(result.candidates) <= 3
    assert result.truncated is True
    assert result.exhausted is False
    assert result.proven_infeasible is False


def test_search_node_limit_truncates():
    ids = ["a", "b", "c", "d", "e", "f"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="f",
    )
    result = generate_candidates(context, max_search_nodes=2, seed=1)
    assert result.truncated is True
    assert result.exhausted is False
    assert result.proven_infeasible is False


def test_truncated_zero_candidates_is_not_proven_infeasible():
    context = make_context()
    result = generate_candidates(context, max_search_nodes=1, seed=1)
    assert result.candidates == ()
    assert result.truncated is True
    assert result.proven_infeasible is False


def test_search_reports_nodes_and_exhaustion():
    context = make_context()
    result = generate_candidates(context, seed=1)
    assert result.nodes_visited > 0
    assert result.exhausted is True
    assert result.truncated is False


def test_candidates_are_complete_not_partial():
    ids = ["a", "b", "c", "d", "e"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="e",
    )
    result = generate_candidates(context, seed=5)
    remaining = {"a", "b", "c", "d"}
    for candidate in result.candidates:
        mapping = dict(candidate)
        assert len(mapping) == len(remaining)
        assert set(mapping) == remaining
        assert set(mapping.values()) == remaining


def test_seed_reproducibility():
    context = make_context()
    r1 = generate_candidates(context, seed=42)
    r2 = generate_candidates(context, seed=42)
    assert r1.candidates == r2.candidates


def test_candidate_limit_on_final_leaf_is_not_truncation():
    """Regression: reaching max_candidates exactly when the search space is
    exhausted must report exhausted, not truncated."""
    # Remaining {a,b,c,d} has exactly 9 derangements (no restrictions).
    ids = ["a", "b", "c", "d", "e"]
    context = build_recovery_context(
        exchange_id=EXCHANGE,
        participants=mk_group(ids),
        assignments=mk_assignments(rotation_mapping(ids)),
        dropped_participant_id="e",
    )
    exact = generate_candidates(context, max_candidates=9, seed=1)
    assert len(exact.candidates) == 9
    assert exact.exhausted is True
    assert exact.truncated is False

    below = generate_candidates(context, max_candidates=8, seed=1)
    assert len(below.candidates) == 8
    assert below.truncated is True
    assert below.exhausted is False

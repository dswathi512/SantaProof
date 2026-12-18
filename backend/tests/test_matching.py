"""Tests for the core matching engine (Phase 2)."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from matching import (
    InfeasibleMatchingError,
    InvalidMatchingError,
    build_adjacency,
    find_perfect_matching,
    initial_draw,
    validate_matching,
)
from models import (
    Assignment,
    Participant,
    ParticipantStatus,
    Restriction,
)

EXCHANGE_ID = "ex-1"
NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


def make_participant(
    participant_id: str,
    *,
    status: ParticipantStatus = ParticipantStatus.JOINED,
    exchange_id: str = EXCHANGE_ID,
) -> Participant:
    return Participant(
        participant_id=participant_id,
        exchange_id=exchange_id,
        user_id=f"user-{participant_id}",
        participation_status=status,
        joined_at=NOW,
    )


def make_group(n: int, prefix: str = "p") -> list[Participant]:
    return [make_participant(f"{prefix}{i}") for i in range(n)]


def make_restriction(giver: str, recipient: str, exchange_id: str = EXCHANGE_ID) -> Restriction:
    return Restriction(exchange_id=exchange_id, giver_id=giver, recipient_id=recipient)


def as_mapping(assignments: list[Assignment]) -> dict[str, str]:
    return {a.giver_id: a.recipient_id for a in assignments}


def assert_valid(assignments, participants, restrictions=()):
    ids = [
        p.participant_id
        for p in participants
        if p.participation_status is ParticipantStatus.JOINED
    ]
    validate_matching(
        assignments,
        exchange_id=EXCHANGE_ID,
        generation=1,
        active_participant_ids=ids,
        restrictions=restrictions,
    )


# --- Basic matching ---------------------------------------------------------


def test_two_participants():
    participants = make_group(2)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=1)
    assert len(assignments) == 2
    mapping = as_mapping(assignments)
    # With 2 participants the only valid draw is the swap.
    assert mapping == {"p0": "p1", "p1": "p0"}
    assert_valid(assignments, participants)


def test_three_participants():
    participants = make_group(3)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=7)
    assert len(assignments) == 3
    givers = {a.giver_id for a in assignments}
    recipients = {a.recipient_id for a in assignments}
    assert givers == {"p0", "p1", "p2"}
    assert recipients == givers
    assert all(a.giver_id != a.recipient_id for a in assignments)
    assert_valid(assignments, participants)


def test_larger_group():
    participants = make_group(12)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=3)
    assert len(assignments) == 12
    assert_valid(assignments, participants)


def test_every_participant_gives_and_receives_exactly_once():
    participants = make_group(6)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=11)
    givers = [a.giver_id for a in assignments]
    recipients = [a.recipient_id for a in assignments]
    assert sorted(givers) == sorted(p.participant_id for p in participants)
    assert sorted(recipients) == sorted(p.participant_id for p in participants)
    assert len(set(givers)) == len(givers)
    assert len(set(recipients)) == len(recipients)


# --- Constraints --------------------------------------------------------------


def test_no_self_assignment():
    participants = make_group(5)
    for seed in range(10):
        assignments = initial_draw(EXCHANGE_ID, participants, seed=seed)
        assert all(a.giver_id != a.recipient_id for a in assignments)


def test_single_directed_restriction_respected():
    participants = make_group(4)
    restrictions = [make_restriction("p0", "p1")]
    for seed in range(10):
        assignments = initial_draw(EXCHANGE_ID, participants, restrictions, seed=seed)
        assert ("p0", "p1") not in {
            (a.giver_id, a.recipient_id) for a in assignments
        }
        assert_valid(assignments, participants, restrictions)


def test_reverse_direction_remains_allowed():
    participants = make_group(4)
    restrictions = [make_restriction("p0", "p1")]
    seen_reverse = False
    for seed in range(50):
        assignments = initial_draw(EXCHANGE_ID, participants, restrictions, seed=seed)
        if as_mapping(assignments).get("p1") == "p0":
            seen_reverse = True
            break
    assert seen_reverse, "expected some seed to produce the reverse-direction edge"


def test_multiple_directed_restrictions():
    participants = make_group(5)
    restrictions = [
        make_restriction("p0", "p1"),
        make_restriction("p1", "p2"),
        make_restriction("p2", "p0"),
        make_restriction("p3", "p4"),
    ]
    for seed in range(10):
        assignments = initial_draw(EXCHANGE_ID, participants, restrictions, seed=seed)
        edges = {(a.giver_id, a.recipient_id) for a in assignments}
        assert not edges & {(r.giver_id, r.recipient_id) for r in restrictions}
        assert_valid(assignments, participants, restrictions)


def test_impossible_matching_raises():
    """Two participants with a cross restriction leave no valid pairing."""
    participants = make_group(2)
    restrictions = [make_restriction("p0", "p1"), make_restriction("p1", "p0")]
    with pytest.raises(InfeasibleMatchingError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


def test_isolated_giver_makes_matching_impossible():
    participants = make_group(4)
    restrictions = [
        make_restriction("p0", "p1"),
        make_restriction("p0", "p2"),
        make_restriction("p0", "p3"),
    ]
    with pytest.raises(InfeasibleMatchingError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


def test_restriction_with_foreign_exchange_rejected():
    participants = make_group(3)
    restrictions = [make_restriction("p0", "p1", exchange_id="other-ex")]
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


def test_restriction_referencing_nonparticipant_rejected():
    participants = make_group(3)
    restrictions = [make_restriction("p0", "ghost")]
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


def test_restriction_referencing_inactive_participant_rejected():
    participants = make_group(3) + [
        make_participant("p9", status=ParticipantStatus.DROPPED_OUT)
    ]
    restrictions = [make_restriction("p0", "p9")]
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


def test_inactive_participants_excluded():
    participants = (
        make_group(4)
        + [make_participant("p9", status=ParticipantStatus.DROPPED_OUT)]
        + [make_participant("p10", status=ParticipantStatus.REMOVED)]
    )
    assignments = initial_draw(EXCHANGE_ID, participants, seed=5)
    involved = {a.giver_id for a in assignments} | {a.recipient_id for a in assignments}
    assert involved == {"p0", "p1", "p2", "p3"}
    assert_valid(assignments, participants)


# --- Correctness ---------------------------------------------------------------


def test_all_assignments_have_correct_exchange_and_generation():
    participants = make_group(4)
    assignments = initial_draw(EXCHANGE_ID, participants, generation=3, seed=2)
    assert all(a.exchange_id == EXCHANGE_ID for a in assignments)
    assert all(a.generation == 3 for a in assignments)
    with pytest.raises(InvalidMatchingError):
        validate_matching(
            assignments,
            exchange_id="other-ex",
            generation=3,
            active_participant_ids=[p.participant_id for p in participants],
        )


def test_default_generation_is_one():
    assignments = initial_draw(EXCHANGE_ID, make_group(3), seed=1)
    assert all(a.generation == 1 for a in assignments)


def test_validator_rejects_wrong_exchange():
    participants = make_group(3)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=1)
    bad = [replace(a, exchange_id="other") for a in assignments]
    with pytest.raises(InvalidMatchingError):
        validate_matching(
            bad,
            exchange_id=EXCHANGE_ID,
            generation=1,
            active_participant_ids=["p0", "p1", "p2"],
        )


def test_validator_rejects_duplicate_giver():
    participants = make_group(3)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=1)
    dup = [
        Assignment(
            exchange_id=EXCHANGE_ID,
            giver_id="p0",
            recipient_id="p1",
            generation=1,
            created_at=NOW,
        ),
        Assignment(
            exchange_id=EXCHANGE_ID,
            giver_id="p0",
            recipient_id="p2",
            generation=1,
            created_at=NOW,
        ),
        assignments[2],
    ]
    with pytest.raises(InvalidMatchingError):
        validate_matching(
            dup,
            exchange_id=EXCHANGE_ID,
            generation=1,
            active_participant_ids=["p0", "p1", "p2"],
        )


def test_validator_rejects_forbidden_pair():
    restrictions = [make_restriction("p0", "p1")]
    # Hand-build a matching that violates the restriction.
    assignments = [
        Assignment(EXCHANGE_ID, "p0", "p1", 1, NOW),
        Assignment(EXCHANGE_ID, "p1", "p2", 1, NOW),
        Assignment(EXCHANGE_ID, "p2", "p0", 1, NOW),
    ]
    with pytest.raises(InvalidMatchingError):
        validate_matching(
            assignments,
            exchange_id=EXCHANGE_ID,
            generation=1,
            active_participant_ids=["p0", "p1", "p2"],
            restrictions=restrictions,
        )


def test_validator_rejects_partial_result():
    participants = make_group(4)
    assignments = initial_draw(EXCHANGE_ID, participants, seed=1)[:2]
    with pytest.raises(InvalidMatchingError):
        validate_matching(
            assignments,
            exchange_id=EXCHANGE_ID,
            generation=1,
            active_participant_ids=[p.participant_id for p in participants],
        )


def test_failure_never_returns_partial_assignments():
    participants = make_group(3)
    restrictions = [
        make_restriction("p0", "p1"),
        make_restriction("p0", "p2"),
    ]
    with pytest.raises(InfeasibleMatchingError):
        initial_draw(EXCHANGE_ID, participants, restrictions, seed=1)


# --- Randomization ---------------------------------------------------------------


def test_same_seed_is_reproducible():
    participants = make_group(6)
    first = as_mapping(initial_draw(EXCHANGE_ID, participants, seed=42))
    second = as_mapping(initial_draw(EXCHANGE_ID, participants, seed=42))
    assert first == second


def test_different_seeds_can_produce_different_valid_results():
    participants = make_group(5)
    mappings = {
        tuple(sorted(as_mapping(initial_draw(EXCHANGE_ID, participants, seed=s)).items()))
        for s in range(30)
    }
    assert len(mappings) > 1, "expected multiple distinct valid matchings"
    for seed in range(30):
        assignments = initial_draw(EXCHANGE_ID, participants, seed=seed)
        assert_valid(assignments, participants)


def test_unseeded_calls_produce_valid_results():
    for _ in range(5):
        assignments = initial_draw(EXCHANGE_ID, make_group(4))
        assert_valid(assignments, make_group(4))


# --- Edge cases ------------------------------------------------------------------


def test_empty_participant_list():
    with pytest.raises(InfeasibleMatchingError):
        initial_draw(EXCHANGE_ID, [], seed=1)


def test_single_participant():
    with pytest.raises(InfeasibleMatchingError):
        initial_draw(EXCHANGE_ID, make_group(1), seed=1)


def test_duplicate_participant_ids_rejected():
    participants = [make_participant("p0"), make_participant("p0"), make_participant("p1")]
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, participants, seed=1)


def test_participant_from_other_exchange_rejected():
    participants = make_group(2) + [make_participant("px", exchange_id="other")]
    # The foreign participant is JOINED but belongs elsewhere.
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, participants[:2] + participants[2:], seed=1)


def test_invalid_participant_type_rejected():
    with pytest.raises(TypeError):
        initial_draw(EXCHANGE_ID, ["p0", "p1"], seed=1)


def test_invalid_restriction_type_rejected():
    with pytest.raises(TypeError):
        initial_draw(EXCHANGE_ID, make_group(3), ["not-a-restriction"], seed=1)


def test_invalid_generation_rejected():
    with pytest.raises(ValueError):
        initial_draw(EXCHANGE_ID, make_group(3), generation=0, seed=1)


def test_solver_returns_empty_for_empty_graph():
    assert find_perfect_matching({}) == {}


def test_solver_returns_none_when_no_perfect_matching():
    adjacency = {"a": ["b"], "b": ["a"], "c": []}
    # 'c' has no recipients; also recipient sets must align — build a case
    # where a giver has zero eligible recipients.
    assert find_perfect_matching(adjacency, seed=1) is None


def test_adjacency_excludes_self_and_forbidden():
    ids = ["a", "b", "c"]
    restrictions = [make_restriction("a", "b")]
    adjacency = build_adjacency(ids, restrictions)
    assert adjacency["a"] == ["c"]
    assert set(adjacency["b"]) == {"a", "c"}
    assert set(adjacency["c"]) == {"a", "b"}

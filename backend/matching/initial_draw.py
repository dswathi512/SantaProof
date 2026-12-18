"""Initial draw — public entry point for generating first-generation
Secret Santa assignments.

Accepts active participants and directed restrictions, produces a complete
validated collection of ``Assignment`` domain models, or raises
``InfeasibleMatchingError``. Never returns partial assignments.

No database writes, encryption, or notifications happen here.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from models import Assignment, Participant, Restriction

from .constraints import (
    active_participant_ids,
    build_adjacency,
    validate_restrictions,
)
from .errors import InfeasibleMatchingError
from .matching_solver import find_perfect_matching
from .validate import validate_matching

INITIAL_GENERATION = 1


def initial_draw(
    exchange_id: str,
    participants: Iterable[Participant],
    restrictions: Iterable[Restriction] = (),
    *,
    generation: int = INITIAL_GENERATION,
    seed: int | None = None,
) -> list[Assignment]:
    """Generate a complete, validated initial assignment.

    Args:
        exchange_id: the exchange these assignments belong to.
        participants: ``Participant`` models; only JOINED participants are
            included. Must contain at least two active participants.
        restrictions: directed ``Restriction`` models for this exchange.
        generation: assignment generation (1 for the initial draw).
        seed: optional random seed for reproducible results (tests only).

    Returns:
        A list of ``Assignment`` models — one per active participant as giver
        and one per active participant as recipient.

    Raises:
        TypeError: inputs are not domain model instances.
        ValueError: malformed input (duplicate IDs, foreign exchange,
            restriction referencing non-participants, bad generation).
        InfeasibleMatchingError: fewer than two active participants or no
            perfect matching exists.
    """
    if not isinstance(generation, int) or isinstance(generation, bool) or generation < 1:
        raise ValueError(f"generation must be a positive integer, got {generation!r}")

    participant_list = list(participants)
    ids = active_participant_ids(participant_list)
    for participant in participant_list:
        if isinstance(participant, Participant) and (
            participant.exchange_id != exchange_id
        ):
            raise ValueError(
                f"participant {participant.participant_id!r} belongs to exchange "
                f"{participant.exchange_id!r}, expected {exchange_id!r}"
            )

    restriction_list = list(restrictions)
    validate_restrictions(
        restriction_list, exchange_id=exchange_id, participant_ids=set(ids)
    )

    if len(ids) < 2:
        raise InfeasibleMatchingError(
            f"a valid draw requires at least two active participants, got {len(ids)}"
        )

    adjacency = build_adjacency(ids, restriction_list)
    matching = find_perfect_matching(adjacency, seed=seed)
    if matching is None:
        raise InfeasibleMatchingError(
            "no perfect matching exists for the given participants and restrictions"
        )

    created_at = datetime.now(UTC)
    assignments = [
        Assignment(
            exchange_id=exchange_id,
            giver_id=giver,
            recipient_id=recipient,
            generation=generation,
            created_at=created_at,
        )
        for giver, recipient in sorted(matching.items())
    ]

    # Independent validation gate — never publish unvalidated assignments.
    validate_matching(
        assignments,
        exchange_id=exchange_id,
        generation=generation,
        active_participant_ids=ids,
        restrictions=restriction_list,
    )
    return assignments

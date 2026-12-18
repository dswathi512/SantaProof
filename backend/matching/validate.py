"""Independent validation of produced matchings.

This module does NOT trust the solver's internal state. It re-checks every
invariant from scratch against the domain models and constraint inputs.
"""

from __future__ import annotations

from collections.abc import Iterable

from models import Assignment, Restriction

from .errors import InvalidMatchingError


def validate_matching(
    assignments: Iterable[Assignment],
    *,
    exchange_id: str,
    generation: int,
    active_participant_ids: Iterable[str],
    restrictions: Iterable[Restriction] = (),
) -> None:
    """Verify a complete matching against all domain invariants.

    Raises ``InvalidMatchingError`` on the first violated invariant.
    """
    active = set(active_participant_ids)
    assignment_list = list(assignments)

    if len(assignment_list) != len(active):
        raise InvalidMatchingError(
            f"assignment count {len(assignment_list)} != active participants {len(active)}"
        )

    givers: list[str] = []
    recipients: list[str] = []
    for assignment in assignment_list:
        if not isinstance(assignment, Assignment):
            raise InvalidMatchingError(
                f"expected Assignment, got {type(assignment).__name__}"
            )
        if assignment.exchange_id != exchange_id:
            raise InvalidMatchingError(
                f"assignment for exchange {assignment.exchange_id!r} "
                f"does not belong to {exchange_id!r}"
            )
        if assignment.generation != generation:
            raise InvalidMatchingError(
                f"assignment generation {assignment.generation} != expected {generation}"
            )
        givers.append(assignment.giver_id)
        recipients.append(assignment.recipient_id)

    if set(givers) != active:
        raise InvalidMatchingError("giver set does not match active participant set")
    if set(recipients) != active:
        raise InvalidMatchingError("recipient set does not match active participant set")
    if len(set(givers)) != len(givers):
        raise InvalidMatchingError("duplicate giver found")
    if len(set(recipients)) != len(recipients):
        raise InvalidMatchingError("duplicate recipient found")

    forbidden = {(r.giver_id, r.recipient_id) for r in restrictions}
    for assignment in assignment_list:
        if assignment.giver_id == assignment.recipient_id:
            raise InvalidMatchingError(
                f"self-assignment: {assignment.giver_id!r}"
            )
        if (assignment.giver_id, assignment.recipient_id) in forbidden:
            raise InvalidMatchingError(
                f"forbidden pair: {assignment.giver_id!r} -> {assignment.recipient_id!r}"
            )

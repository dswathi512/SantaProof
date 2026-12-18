"""Constraint handling for the matching engine.

Builds the eligible bipartite graph (active participants as both givers and
recipients) and validates that restrictions are well-formed for the exchange.
"""

from __future__ import annotations

from collections.abc import Iterable

from models import Participant, ParticipantStatus, Restriction


def active_participant_ids(participants: Iterable[Participant]) -> list[str]:
    """Return the IDs of active (JOINED) participants.

    Only ``Participant`` instances are accepted. Duplicate participant IDs
    are rejected. Participants in any other status are excluded.
    """
    ids: list[str] = []
    seen: set[str] = set()
    for participant in participants:
        if not isinstance(participant, Participant):
            raise TypeError(
                f"participants must be Participant instances, got {type(participant).__name__}"
            )
        if participant.participation_status is not ParticipantStatus.JOINED:
            continue
        if participant.participant_id in seen:
            raise ValueError(f"duplicate participant_id: {participant.participant_id!r}")
        seen.add(participant.participant_id)
        ids.append(participant.participant_id)
    return ids


def validate_restrictions(
    restrictions: Iterable[Restriction],
    *,
    exchange_id: str,
    participant_ids: set[str],
) -> None:
    """Ensure every restriction is valid for this exchange's active set.

    - Must belong to ``exchange_id``.
    - Both endpoints must be active participants of the exchange.
    - Self-restrictions are rejected (defensive; the model already enforces).
    """
    for restriction in restrictions:
        if not isinstance(restriction, Restriction):
            raise TypeError(
                f"restrictions must be Restriction instances, got {type(restriction).__name__}"
            )
        if restriction.exchange_id != exchange_id:
            raise ValueError(
                f"restriction belongs to exchange {restriction.exchange_id!r}, "
                f"expected {exchange_id!r}"
            )
        for endpoint, label in (
            (restriction.giver_id, "giver_id"),
            (restriction.recipient_id, "recipient_id"),
        ):
            if endpoint not in participant_ids:
                raise ValueError(
                    f"restriction {label} {endpoint!r} is not an active participant "
                    f"of exchange {exchange_id!r}"
                )
        if restriction.giver_id == restriction.recipient_id:
            raise ValueError("restriction cannot target the giver itself")


def build_adjacency(
    participant_ids: Iterable[str],
    restrictions: Iterable[Restriction],
) -> dict[str, list[str]]:
    """Build the eligible giver -> recipients adjacency.

    Excludes self-assignments and every directed forbidden pair. A
    restriction ``A -> B`` removes only that direction; ``B -> A`` remains
    eligible.
    """
    ids = list(participant_ids)
    forbidden = {(r.giver_id, r.recipient_id) for r in restrictions}
    return {
        giver: [
            recipient
            for recipient in ids
            if recipient != giver and (giver, recipient) not in forbidden
        ]
        for giver in ids
    }

"""Shared authorization predicates for application services.

These helpers centralize only the *lookup + status predicates* that
were previously duplicated across services. They deliberately do NOT
merge organizer and participant permissions: ``require_organizer``
grants organizer-only operations, while ``require_joined_participant``
and ``require_roster_access`` resolve participant records with no
organizer bypass. Each service keeps its own policy decisions and
error types.
"""

from __future__ import annotations

from models import Exchange, Participant, ParticipantStatus
from repositories import ParticipantRepository

from .errors import UnauthorizedError


def require_organizer(exchange: Exchange, actor_user_id: str) -> None:
    """The actor must be the exchange organizer.

    Organizer permissions are independent of participant status: an
    ORGANIZER_ONLY creator and an organizer-player both pass here.
    """
    if exchange.organizer_id != actor_user_id:
        raise UnauthorizedError(
            f"user {actor_user_id!r} is not the organizer of exchange "
            f"{exchange.exchange_id!r}"
        )


def require_joined_participant(
    participants: ParticipantRepository,
    exchange_id: str,
    actor_user_id: str,
) -> Participant:
    """Resolve the actor's JOINED participant record in the exchange.

    No organizer bypass: an ORGANIZER_ONLY creator has no participant
    record and is denied; an organizer-player is treated like any other
    participant. DROPPED_OUT/REMOVED records and outsiders are denied.
    """
    for p in participants.list_by_exchange(exchange_id):
        if p.user_id == actor_user_id:
            if p.participation_status is ParticipantStatus.JOINED:
                return p
            raise UnauthorizedError(
                f"participant {p.participant_id!r} is "
                f"{p.participation_status.value!r} and may not access "
                "exchange resources"
            )
    raise UnauthorizedError(
        f"user {actor_user_id!r} is not a participant of exchange "
        f"{exchange_id!r}"
    )


def require_roster_access(
    exchange: Exchange,
    participants: ParticipantRepository,
    actor_user_id: str,
) -> None:
    """Organizer, or a participant whose status is JOINED, may read the
    roster. DROPPED_OUT/REMOVED records do not grant access."""
    if exchange.organizer_id == actor_user_id:
        return
    for p in participants.list_by_exchange(exchange.exchange_id):
        if (
            p.user_id == actor_user_id
            and p.participation_status is ParticipantStatus.JOINED
        ):
            return
    raise UnauthorizedError(
        f"user {actor_user_id!r} may not access participants of exchange "
        f"{exchange.exchange_id!r}"
    )

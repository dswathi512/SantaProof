"""Participant application service.

Join/leave/status/restriction rules for exchange participants. All state
changes go through injected repositories — no globals, no storage details.

Key rules enforced here:
- Only existing users may join; each user participates at most once per
  exchange (checked by ``user_id``, so a second participant_id cannot
  bypass uniqueness).
- Joining requires the exchange to be OPEN.
- Status changes require the actor to be the participant themself or the
  exchange organizer.
- Restrictions are directed and validated against same-exchange
  participants.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from models import (
    ExchangeStatus,
    OrganizerParticipationMode,
    Participant,
    ParticipantStatus,
    Restriction,
)
from repositories import (
    DuplicateError,
    ExchangeRepository,
    NotFoundError,
    ParticipantRepository,
    RestrictionRepository,
    UserRepository,
)

from .errors import (
    DuplicateParticipationError,
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InvalidParticipantTransitionError,
    InvalidRestrictionError,
    ParticipantNotFoundError,
    UnauthorizedError,
    UserNotFoundError,
)

# Allowed participant status transitions.
_STATUS_TRANSITIONS: dict[ParticipantStatus, frozenset[ParticipantStatus]] = {
    ParticipantStatus.JOINED: frozenset(
        {ParticipantStatus.DROPPED_OUT, ParticipantStatus.REMOVED}
    ),
    ParticipantStatus.DROPPED_OUT: frozenset(),
    ParticipantStatus.REMOVED: frozenset(),
}


class ParticipantService:
    def __init__(
        self,
        *,
        users: UserRepository,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        restrictions: RestrictionRepository,
    ) -> None:
        self._users = users
        self._exchanges = exchanges
        self._participants = participants
        self._restrictions = restrictions

    # -- reads ---------------------------------------------------------------

    def list_participants(
        self, exchange_id: str, *, actor_user_id: str
    ) -> tuple[Participant, ...]:
        """Roster access: the organizer, or a currently JOINED participant.
        Dropped-out/removed participants and outsiders are denied."""
        exchange = self._require_exchange(exchange_id)
        self._require_roster_access(exchange, actor_user_id)
        return self._participants.list_by_exchange(exchange_id)

    def get_participant(
        self, exchange_id: str, participant_id: str, *, actor_user_id: str
    ) -> Participant:
        """Single participant record under the same roster access rules.
        Authorization is checked before existence to avoid leaking whether
        a participant_id exists."""
        exchange = self._require_exchange(exchange_id)
        self._require_roster_access(exchange, actor_user_id)
        try:
            return self._participants.get(exchange_id, participant_id)
        except NotFoundError:
            raise ParticipantNotFoundError(
                f"participant not found in exchange {exchange_id!r}: "
                f"{participant_id!r}"
            ) from None

    # -- joining / leaving -----------------------------------------------------

    def join_exchange(
        self,
        exchange_id: str,
        *,
        user_id: str,
        participant_id: str | None = None,
        joined_at: datetime | None = None,
    ) -> Participant:
        """Add a user as a participant. The exchange must be OPEN and the
        user must not already participate (by ``user_id``)."""
        exchange = self._require_exchange(exchange_id)
        if (
            exchange.organizer_id == user_id
            and exchange.organizer_mode is OrganizerParticipationMode.ORGANIZER_ONLY
        ):
            raise UnauthorizedError(
                f"user {user_id!r} is the organizer of exchange {exchange_id!r} "
                "in ORGANIZER_ONLY mode and cannot join as a participant"
            )
        if exchange.status is not ExchangeStatus.OPEN:
            raise ExchangeNotAcceptingParticipantsError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "only OPEN exchanges accept participants"
            )
        if not self._users.exists(user_id):
            raise UserNotFoundError(f"user not found: {user_id!r}")
        for existing in self._participants.list_by_exchange(exchange_id):
            if existing.user_id == user_id:
                raise DuplicateParticipationError(
                    f"user {user_id!r} already participates in exchange "
                    f"{exchange_id!r}"
                )
        pid = participant_id or f"prt-{uuid.uuid4().hex[:12]}"
        participant = Participant(
            participant_id=pid,
            exchange_id=exchange_id,
            user_id=user_id,
            participation_status=ParticipantStatus.JOINED,
            joined_at=joined_at or datetime.now(UTC),
        )
        try:
            self._participants.add(participant)
        except DuplicateError:
            raise DuplicateParticipationError(
                f"participant ID {pid!r} already exists in exchange "
                f"{exchange_id!r}"
            ) from None
        return participant

    def leave_exchange(
        self, exchange_id: str, participant_id: str, *, actor_user_id: str
    ) -> Participant:
        """A participant drops out of the exchange (self-service)."""
        return self.update_status(
            exchange_id,
            participant_id,
            ParticipantStatus.DROPPED_OUT,
            actor_user_id=actor_user_id,
        )

    def update_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
        *,
        actor_user_id: str,
    ) -> Participant:
        """Change a participant's status. Allowed for the participant
        themself or the exchange organizer; transitions are validated."""
        exchange = self._require_exchange(exchange_id)
        participant = self.get_participant(
            exchange_id, participant_id, actor_user_id=actor_user_id
        )
        self._require_status_actor(exchange, participant, actor_user_id)
        is_self = participant.user_id == actor_user_id
        is_organizer = exchange.organizer_id == actor_user_id
        if status is ParticipantStatus.REMOVED and (is_self or not is_organizer):
            # REMOVED is organizer-only AND never self-service — a
            # participant (including an organizer-player) leaves via
            # leave_exchange() -> DROPPED_OUT instead.
            raise UnauthorizedError(
                "only the organizer may mark ANOTHER participant REMOVED; "
                "use leave_exchange to drop out"
            )
        allowed = _STATUS_TRANSITIONS[participant.participation_status]
        if status not in allowed:
            raise InvalidParticipantTransitionError(
                f"invalid participant status transition: "
                f"{participant.participation_status.value!r} -> {status.value!r}"
            )
        return self._participants.update_status(exchange_id, participant_id, status)

    # -- restrictions -----------------------------------------------------------

    def add_restriction(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        giver_participant_id: str,
        recipient_participant_id: str,
    ) -> Restriction:
        """Add a directed restriction. The actor must be the giver (a
        participant restricts who THEY cannot buy for). Both participants
        must belong to this exchange; self-restrictions and duplicates are
        rejected."""
        self._require_exchange(exchange_id)
        giver = self.get_participant(
            exchange_id, giver_participant_id, actor_user_id=actor_user_id
        )
        self.get_participant(
            exchange_id, recipient_participant_id, actor_user_id=actor_user_id
        )
        if giver.user_id != actor_user_id:
            raise UnauthorizedError(
                f"only the giver may add a restriction for themselves; "
                f"actor {actor_user_id!r} is not giver "
                f"{giver_participant_id!r}"
            )
        if giver_participant_id == recipient_participant_id:
            raise InvalidRestrictionError("a participant cannot restrict themself")
        restriction = Restriction(
            exchange_id=exchange_id,
            giver_id=giver_participant_id,
            recipient_id=recipient_participant_id,
        )
        try:
            self._restrictions.add(restriction)
        except DuplicateError:
            raise InvalidRestrictionError(
                f"duplicate restriction: {giver_participant_id!r} -> "
                f"{recipient_participant_id!r}"
            ) from None
        return restriction

    def list_restrictions(
        self, exchange_id: str, *, actor_user_id: str
    ) -> tuple[Restriction, ...]:
        """Restrictions are private to their giver: a JOINED participant
        sees only restrictions they created. There is currently no
        documented product requirement for organizer read access, so an
        organizer without a JOINED participant record is denied as well.
        If organizer administration is needed later, expose a separate
        narrowly-scoped method rather than the full list here."""
        exchange = self._require_exchange(exchange_id)
        actor_participant = self._require_joined_actor_participant(
            exchange, actor_user_id
        )
        return tuple(
            r
            for r in self._restrictions.list_by_exchange(exchange_id)
            if r.giver_id == actor_participant.participant_id
        )

    # -- internals ---------------------------------------------------------------

    def _require_exchange(self, exchange_id: str):
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

    def _require_roster_access(self, exchange, actor_user_id: str) -> None:
        """Organizer, or a participant whose status is JOINED, may read the
        roster. DROPPED_OUT/REMOVED records do not grant access."""
        if exchange.organizer_id == actor_user_id:
            return
        for p in self._participants.list_by_exchange(exchange.exchange_id):
            if (
                p.user_id == actor_user_id
                and p.participation_status is ParticipantStatus.JOINED
            ):
                return
        raise UnauthorizedError(
            f"user {actor_user_id!r} may not access participants of exchange "
            f"{exchange.exchange_id!r}"
        )

    def _require_joined_actor_participant(
        self, exchange, actor_user_id: str
    ) -> Participant:
        """Resolve the actor's JOINED participant record in this exchange.
        Raises ``UnauthorizedError`` for outsiders, organizers without a
        participant record, and DROPPED_OUT/REMOVED participants."""
        for p in self._participants.list_by_exchange(exchange.exchange_id):
            if p.user_id == actor_user_id:
                if p.participation_status is ParticipantStatus.JOINED:
                    return p
                raise UnauthorizedError(
                    f"participant {p.participant_id!r} is "
                    f"{p.participation_status.value!r} and may not access "
                    "exchange restrictions"
                )
        raise UnauthorizedError(
            f"user {actor_user_id!r} is not a participant of exchange "
            f"{exchange.exchange_id!r}"
        )

    @staticmethod
    def _require_status_actor(
        exchange, participant: Participant, actor_user_id: str
    ) -> None:
        is_self = participant.user_id == actor_user_id
        is_organizer = exchange.organizer_id == actor_user_id
        if not (is_self or is_organizer):
            raise UnauthorizedError(
                f"user {actor_user_id!r} may not change status of participant "
                f"{participant.participant_id!r}"
            )

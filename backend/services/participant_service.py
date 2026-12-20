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
    UnitOfWork,
    UserRepository,
)

from ._authz import require_joined_participant, require_roster_access
from .errors import (
    DuplicateParticipationError,
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InvalidLifecycleTransitionError,
    InvalidParticipantTransitionError,
    InvalidRestrictionError,
    ParticipantNotFoundError,
    RestrictionNotFoundError,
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

# Once the exchange reaches a terminal state the roster is frozen:
# post-draw (CLOSED/COMPLETED) changes must go through RecoveryService,
# and CANCELLED exchanges permit no roster mutation at all.
_ROSTER_FROZEN_STATUSES = frozenset(
    {
        ExchangeStatus.CLOSED,
        ExchangeStatus.COMPLETED,
        ExchangeStatus.CANCELLED,
    }
)

# Restrictions may only be declared while the roster is still forming.
_RESTRICTION_EDITABLE_STATUSES = frozenset(
    {ExchangeStatus.DRAFT, ExchangeStatus.OPEN}
)


class ParticipantService:
    def __init__(
        self,
        *,
        users: UserRepository,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        restrictions: RestrictionRepository,
        unit_of_work: UnitOfWork | None = None,
    ) -> None:
        self._users = users
        self._exchanges = exchanges
        self._participants = participants
        self._restrictions = restrictions
        self._uow = unit_of_work

    # -- reads ---------------------------------------------------------------

    def list_participants(
        self, exchange_id: str, *, actor_user_id: str
    ) -> tuple[Participant, ...]:
        """Roster access: the organizer, or a currently JOINED participant.
        Dropped-out/removed participants and outsiders are denied."""
        exchange = self._require_exchange(exchange_id)
        require_roster_access(exchange, self._participants, actor_user_id)
        return self._participants.list_by_exchange(exchange_id)

    # Display names are for RECOGNITION ONLY — never authorization.
    # They come from the canonical ``User.display_name`` set at
    # provisioning; a missing user record falls back to a neutral label
    # rather than leaking anything or failing the roster.
    FALLBACK_DISPLAY_NAME = "Unnamed participant"

    def participant_display_names(
        self, exchange_id: str, *, actor_user_id: str
    ) -> dict[str, str]:
        """Map ``participant_id`` -> display name for the roster.

        Same authorization as ``list_participants`` (organizer or JOINED
        participant). Only ``display_name`` leaves this method — user
        IDs, emails and other profile fields never do."""
        exchange = self._require_exchange(exchange_id)
        require_roster_access(exchange, self._participants, actor_user_id)
        names: dict[str, str] = {}
        for p in self._participants.list_by_exchange(exchange_id):
            try:
                name = self._users.get(p.user_id).display_name.strip()
            except NotFoundError:
                name = ""
            names[p.participant_id] = name or self.FALLBACK_DISPLAY_NAME
        return names

    def get_participant(
        self, exchange_id: str, participant_id: str, *, actor_user_id: str
    ) -> Participant:
        """Single participant record under the same roster access rules.
        Authorization is checked before existence to avoid leaking whether
        a participant_id exists."""
        exchange = self._require_exchange(exchange_id)
        require_roster_access(exchange, self._participants, actor_user_id)
        try:
            return self._participants.get(exchange_id, participant_id)
        except NotFoundError:
            raise ParticipantNotFoundError(
                f"participant not found in exchange {exchange_id!r}: "
                f"{participant_id!r}"
            ) from None

    def get_my_participant(
        self, exchange_id: str, *, actor_user_id: str
    ) -> Participant:
        """Return the caller's own participant record in this exchange.

        Resolved entirely from the authenticated identity — no
        client-supplied participant or user ID is accepted. Only JOINED
        participants resolve; everyone else gets UnauthorizedError."""
        self._require_exchange(exchange_id)
        return require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )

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
            if self._uow is not None:
                self._uow.participants.add(participant)
                self._uow.bump_roster_version(exchange_id)
                self._uow.commit()
            else:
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
        if exchange.status in _ROSTER_FROZEN_STATUSES:
            # Authorization is established first: only an authorized
            # actor learns the exchange is in a roster-frozen state.
            raise InvalidLifecycleTransitionError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "participant status changes are not permitted in this "
                "exchange state"
            )
        allowed = _STATUS_TRANSITIONS[participant.participation_status]
        if status not in allowed:
            raise InvalidParticipantTransitionError(
                f"invalid participant status transition: "
                f"{participant.participation_status.value!r} -> {status.value!r}"
            )
        if self._uow is not None:
            self._uow.participants.update_status(
                exchange_id, participant_id, status
            )
            self._uow.bump_roster_version(exchange_id)
            self._uow.commit()
            return self._participants.get(exchange_id, participant_id)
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
        rejected. Restrictions may only be added while the exchange is
        DRAFT or OPEN — the roster is fixed once the draw runs."""
        exchange = self._require_exchange(exchange_id)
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
        if exchange.status not in _RESTRICTION_EDITABLE_STATUSES:
            # Authorization is established first: only an authorized
            # giver-actor learns the exchange is past the editable
            # lifecycle window.
            raise InvalidLifecycleTransitionError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "restrictions can only be added while DRAFT or OPEN"
            )
        if giver_participant_id == recipient_participant_id:
            raise InvalidRestrictionError("a participant cannot restrict themself")
        restriction = Restriction(
            exchange_id=exchange_id,
            giver_id=giver_participant_id,
            recipient_id=recipient_participant_id,
        )
        try:
            if self._uow is not None:
                self._uow.restrictions.add(restriction)
                self._uow.bump_roster_version(exchange_id)
                self._uow.commit()
            else:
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
        self._require_exchange(exchange_id)
        actor_participant = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        return tuple(
            r
            for r in self._restrictions.list_by_exchange(exchange_id)
            if r.giver_id == actor_participant.participant_id
        )

    def has_restrictions(
        self, exchange_id: str, *, actor_user_id: str
    ) -> bool:
        """Aggregate-only indicator: True when ANY restriction exists in
        the exchange. Authorized for the organizer or a roster-access
        (JOINED) participant via ``require_roster_access``. Returns a
        bare boolean — never counts, givers, recipients or pairings."""
        exchange = self._require_exchange(exchange_id)
        require_roster_access(exchange, self._participants, actor_user_id)
        return bool(self._restrictions.list_by_exchange(exchange_id))

    def remove_restriction(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        recipient_participant_id: str,
    ) -> None:
        """Delete one of the actor's own restrictions.

        The giver is always the caller's resolved participant record —
        a participant can only remove restrictions they created. The
        recipient must be a participant of this exchange, self-targets
        are rejected, and the same DRAFT/OPEN lifecycle window as
        ``add_restriction`` applies."""
        exchange = self._require_exchange(exchange_id)
        actor = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        self.get_participant(
            exchange_id,
            recipient_participant_id,
            actor_user_id=actor_user_id,
        )
        if exchange.status not in _RESTRICTION_EDITABLE_STATUSES:
            raise InvalidLifecycleTransitionError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "restrictions can only be removed while DRAFT or OPEN"
            )
        if recipient_participant_id == actor.participant_id:
            raise InvalidRestrictionError(
                "a participant cannot restrict themself"
            )
        own = {
            (r.giver_id, r.recipient_id)
            for r in self._restrictions.list_by_exchange(exchange_id)
            if r.giver_id == actor.participant_id
        }
        if (actor.participant_id, recipient_participant_id) not in own:
            raise RestrictionNotFoundError(
                f"no restriction from {actor.participant_id!r} to "
                f"{recipient_participant_id!r} in exchange {exchange_id!r}"
            )
        if self._uow is not None:
            self._uow.restrictions.delete(
                exchange_id, actor.participant_id, recipient_participant_id
            )
            self._uow.bump_roster_version(exchange_id)
            self._uow.commit()
        else:
            self._restrictions.delete(
                exchange_id, actor.participant_id, recipient_participant_id
            )

    # -- internals ---------------------------------------------------------------

    def _require_exchange(self, exchange_id: str):
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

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

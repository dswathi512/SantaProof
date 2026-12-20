"""Exchange application service.

Business rules for creating, reading, updating and transitioning
exchanges. All state changes go through repository interfaces injected
at construction — no globals, no storage details here.

Organizer vs participant are separate roles: the organizer may or may
not also hold a ``Participant`` record, chosen at creation via
``OrganizerParticipationMode``. Neither role grants access to assignment
mappings — this service exposes none.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime

from models import (
    Exchange,
    ExchangeStatus,
    OrganizerParticipationMode,
    Participant,
    ParticipantStatus,
)
from repositories import (
    ExchangeRepository,
    NotFoundError,
    ParticipantRepository,
    UnitOfWork,
    UserRepository,
)

from ._authz import require_organizer
from .errors import (
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InvalidLifecycleTransitionError,
    InvalidOrganizerModeError,
    UserNotFoundError,
)

# Allowed lifecycle transitions. DRAFT is the creation state.
_TRANSITIONS: dict[ExchangeStatus, frozenset[ExchangeStatus]] = {
    ExchangeStatus.DRAFT: frozenset({ExchangeStatus.OPEN, ExchangeStatus.CANCELLED}),
    ExchangeStatus.OPEN: frozenset({ExchangeStatus.CLOSED, ExchangeStatus.CANCELLED}),
    ExchangeStatus.CLOSED: frozenset({ExchangeStatus.COMPLETED}),
    ExchangeStatus.COMPLETED: frozenset(),
    ExchangeStatus.CANCELLED: frozenset(),
}

# Settings may only be edited before the draw is locked in.
_EDITABLE_STATUSES = frozenset({ExchangeStatus.DRAFT, ExchangeStatus.OPEN})


class ExchangeService:
    def __init__(
        self,
        *,
        users: UserRepository,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        unit_of_work: UnitOfWork | None = None,
    ) -> None:
        self._users = users
        self._exchanges = exchanges
        self._participants = participants
        self._uow = unit_of_work

    # -- creation ---------------------------------------------------------

    def create_exchange(
        self,
        *,
        organizer_id: str,
        name: str,
        budget_amount: float,
        currency: str,
        exchange_date: date,
        organizer_mode: OrganizerParticipationMode,
        exchange_id: str | None = None,
        created_at: datetime | None = None,
    ) -> Exchange:
        """Create an exchange and, for ORGANIZER_AND_PARTICIPANT, the
        organizer's own participant record.

        The organizer must be an existing user. The exchange starts in
        DRAFT; opening is a separate lifecycle transition.
        """
        if not isinstance(organizer_mode, OrganizerParticipationMode):
            raise InvalidOrganizerModeError(
                f"organizer_mode must be an OrganizerParticipationMode, "
                f"got {organizer_mode!r}"
            )
        if not self._users.exists(organizer_id):
            raise UserNotFoundError(f"organizer user not found: {organizer_id!r}")

        eid = exchange_id or f"ex-{uuid.uuid4().hex[:12]}"
        exchange = Exchange(
            exchange_id=eid,
            organizer_id=organizer_id,
            name=name,
            budget_amount=budget_amount,
            currency=currency,
            exchange_date=exchange_date,
            status=ExchangeStatus.DRAFT,
            version=1,
            created_at=created_at or datetime.now(UTC),
            organizer_mode=organizer_mode,
        )
        self._exchanges.add(exchange)

        if organizer_mode is OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT:
            organizer_participant = Participant(
                participant_id=f"prt-{uuid.uuid4().hex[:12]}",
                exchange_id=eid,
                user_id=organizer_id,
                participation_status=ParticipantStatus.JOINED,
                joined_at=exchange.created_at,
            )
            if self._uow is not None:
                self._uow.participants.add(organizer_participant)
                self._uow.bump_roster_version(eid)
                self._uow.commit()
            else:
                self._participants.add(organizer_participant)
        return exchange

    # -- reads --------------------------------------------------------------

    def get_exchange(self, exchange_id: str) -> Exchange:
        """Unscoped read for trusted internal workflows only — NOT
        exposed through the HTTP handler. Request-facing reads must use
        ``get_exchange_for_actor``."""
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

    def get_exchange_for_actor(
        self, exchange_id: str, *, actor_user_id: str
    ) -> Exchange:
        """Actor-aware exchange metadata read.

        The organizer always passes (independent of participant status).
        A JOINED participant passes; DROPPED_OUT/REMOVED participants,
        outsiders and unknown IDs all get ``ExchangeNotFoundError`` — a
        uniform 404 that reveals neither membership nor existence.
        """
        exchange = self.get_exchange(exchange_id)
        if exchange.organizer_id == actor_user_id:
            return exchange
        for p in self._participants.list_by_exchange(exchange_id):
            if p.user_id == actor_user_id:
                if p.participation_status is ParticipantStatus.JOINED:
                    return exchange
                break
        raise ExchangeNotFoundError(
            f"exchange not found: {exchange_id!r}"
        )

    def list_exchanges_by_organizer(self, organizer_id: str) -> tuple[Exchange, ...]:
        return self._exchanges.list_by_organizer(organizer_id)

    def list_joined_exchanges(
        self, actor_user_id: str
    ) -> tuple[Exchange, ...]:
        """Exchanges where the actor holds a JOINED participant record.

        Resolved via the ``UserIdIndex`` GSI (``list_by_user``) — no
        table scans. Only currently-JOINED participation grants access;
        DROPPED_OUT/REMOVED records are excluded. One record per
        (exchange, user) means no duplicates; an organizer who also
        participates appears here AND in their organized list — the
        caller merges by ``exchange_id``."""
        seen: set[str] = set()
        result: list[Exchange] = []
        for p in self._participants.list_by_user(actor_user_id):
            if (
                p.participation_status is not ParticipantStatus.JOINED
                or p.exchange_id in seen
            ):
                continue
            seen.add(p.exchange_id)
            try:
                result.append(self._exchanges.get(p.exchange_id))
            except NotFoundError:
                continue  # orphaned participant row — skip, never 500
        return tuple(result)

    # -- updates ------------------------------------------------------------

    def update_settings(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        name: str | None = None,
        budget_amount: float | None = None,
        currency: str | None = None,
        exchange_date: date | None = None,
    ) -> Exchange:
        """Update editable settings. Organizer-only, and only while the
        exchange is DRAFT or OPEN. ``organizer_mode`` is immutable — it is
        not an editable setting."""
        exchange = self.get_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        if exchange.status not in _EDITABLE_STATUSES:
            raise ExchangeNotAcceptingParticipantsError(
                f"exchange settings cannot be edited in status "
                f"{exchange.status.value!r}"
            )
        updated = replace(
            exchange,
            name=name if name is not None else exchange.name,
            budget_amount=(
                budget_amount if budget_amount is not None else exchange.budget_amount
            ),
            currency=currency if currency is not None else exchange.currency,
            exchange_date=(
                exchange_date if exchange_date is not None else exchange.exchange_date
            ),
            version=exchange.version + 1,
        )
        self._exchanges.update(updated)
        return updated

    def transition_status(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        target: ExchangeStatus,
    ) -> Exchange:
        """Move the exchange along its lifecycle. Organizer-only."""
        if not isinstance(target, ExchangeStatus):
            raise ValueError(f"target must be an ExchangeStatus, got {target!r}")
        exchange = self.get_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        allowed = _TRANSITIONS[exchange.status]
        if target not in allowed:
            raise InvalidLifecycleTransitionError(
                f"cannot transition exchange from {exchange.status.value!r} "
                f"to {target.value!r}"
            )
        updated = replace(exchange, status=target, version=exchange.version + 1)
        self._exchanges.update(updated)
        return updated

    # -- internals -----------------------------------------------------------

    @staticmethod
    def _require_organizer(exchange: Exchange, actor_user_id: str) -> None:
        require_organizer(exchange, actor_user_id)

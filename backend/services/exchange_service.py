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
    UserRepository,
)

from .errors import (
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InvalidLifecycleTransitionError,
    InvalidOrganizerModeError,
    UnauthorizedError,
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
    ) -> None:
        self._users = users
        self._exchanges = exchanges
        self._participants = participants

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
            self._participants.add(
                Participant(
                    participant_id=f"prt-{uuid.uuid4().hex[:12]}",
                    exchange_id=eid,
                    user_id=organizer_id,
                    participation_status=ParticipantStatus.JOINED,
                    joined_at=exchange.created_at,
                )
            )
        return exchange

    # -- reads --------------------------------------------------------------

    def get_exchange(self, exchange_id: str) -> Exchange:
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

    def list_exchanges_by_organizer(self, organizer_id: str) -> tuple[Exchange, ...]:
        return self._exchanges.list_by_organizer(organizer_id)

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
        if exchange.organizer_id != actor_user_id:
            raise UnauthorizedError(
                f"user {actor_user_id!r} is not the organizer of exchange "
                f"{exchange.exchange_id!r}"
            )

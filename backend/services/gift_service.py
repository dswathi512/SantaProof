"""Gift progress application service.

Per-giver gift tracking within an exchange. All participant access is
resolved from the JWT-derived ``actor_user_id`` — client-supplied
identity is never accepted. Progress is keyed by the actor's own
``participant_id`` (``giver_id``), so records survive assignment
regeneration by design: that persistence is what lets the recovery
engine evaluate ``purchase_disruption`` when recipients change.

Reads/writes are gated on a *consistent* active assignment via
``AssignmentService.get_my_assignment`` — while a recovery proposal is
pending or a generation is inconsistent, gift progress fails closed
exactly like assignment reads.
"""

from __future__ import annotations

from typing import Any

from models import (
    GiftProgress,
    GiftStatus,
    GiftTransferability,
    ParticipantStatus,
)
from repositories import (
    ExchangeRepository,
    GiftProgressRepository,
    NotFoundError,
    ParticipantRepository,
    UnitOfWork,
)

from ._authz import require_joined_participant, require_organizer
from .assignment_service import AssignmentService
from .errors import ExchangeNotFoundError, NoActiveGenerationError

# Statuses counted in the organizer summary, in display order.
SUMMARY_STATUSES = (
    GiftStatus.NOT_STARTED,
    GiftStatus.PLANNING,
    GiftStatus.PURCHASED,
    GiftStatus.WRAPPED_READY,
)


class GiftService:
    def __init__(
        self,
        *,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        assignments: AssignmentService,
        gifts: GiftProgressRepository,
        unit_of_work: UnitOfWork | None = None,
    ) -> None:
        self._exchanges = exchanges
        self._participants = participants
        self._assignments = assignments
        self._gifts = gifts
        self._uow = unit_of_work

    # -- participant-facing ----------------------------------------------------

    def get_my_gift_progress(
        self, exchange_id: str, *, actor_user_id: str
    ) -> GiftProgress | None:
        """The caller's own gift progress, or None when no record exists
        or no draw has produced a consistent assignment yet."""
        self._require_exchange(exchange_id)
        participant = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        if self._assignments.get_my_assignment(
            exchange_id, actor_user_id=actor_user_id
        ) is None:
            return None
        try:
            return self._gifts.get(exchange_id, participant.participant_id)
        except NotFoundError:
            return None

    def update_my_gift_progress(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        status: GiftStatus,
        transferability: GiftTransferability | None = None,
        category: str | None = None,
        compatible_categories: list[str] | None = None,
        personalized: bool | None = None,
    ) -> GiftProgress:
        """Create or replace the caller's own gift progress.

        Requires a consistent active assignment — there is nothing to
        buy for before the draw. Ownership is the resolved participant
        record; optional fields are validated by the ``GiftProgress``
        model. Repeated updates are idempotent upserts on
        (exchange_id, giver_id)."""
        self._require_exchange(exchange_id)
        participant = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        if (
            self._assignments.get_my_assignment(
                exchange_id, actor_user_id=actor_user_id
            )
            is None
        ):
            raise NoActiveGenerationError(
                f"exchange {exchange_id!r} has no active assignment "
                "generation to track gift progress against"
            )
        progress = GiftProgress(
            exchange_id=exchange_id,
            giver_id=participant.participant_id,
            status=status,
            transferability=transferability,
            category=category,
            compatible_categories=compatible_categories,
            personalized=personalized,
        )
        if self._uow is not None:
            self._uow.gifts.save(progress)
            self._uow.commit()
        else:
            self._gifts.save(progress)
        return progress

    # -- organizer-facing ---------------------------------------------------------

    def gift_progress_summary(
        self, exchange_id: str, *, actor_user_id: str
    ) -> dict[str, Any]:
        """Aggregate gift progress for the organizer.

        Returns counts by status ONLY — never participant IDs, names,
        recipients or per-person records. The denominator is the current
        JOINED roster: participants without a record count as
        ``not_started``. ``has_active_draw`` is False before the draw so
        clients can show a clear empty state."""
        exchange = self._require_exchange(exchange_id)
        require_organizer(exchange, actor_user_id)
        by_status = {s.value: 0 for s in SUMMARY_STATUSES}
        joined = [
            p
            for p in self._participants.list_by_exchange(exchange_id)
            if p.participation_status is ParticipantStatus.JOINED
        ]
        if exchange.active_generation is not None:
            records = {
                g.giver_id: g.status
                for g in self._gifts.list_by_exchange(exchange_id)
            }
            for p in joined:
                status = records.get(p.participant_id, GiftStatus.NOT_STARTED)
                by_status[status.value] += 1
        return {
            "has_active_draw": exchange.active_generation is not None,
            "total": len(joined) if exchange.active_generation is not None else 0,
            "by_status": by_status,
        }

    # -- internals ---------------------------------------------------------------

    def _require_exchange(self, exchange_id: str):
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

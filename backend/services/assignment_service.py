"""Assignment application service.

Connects the Phase 2 matching engine to persisted assignment generations
without weakening assignment privacy:

- ``run_initial_draw`` is organizer-only, requires an OPEN exchange, and
  persists a complete validated generation via the repository's atomic
  ``replace_generation``. On success the exchange transitions OPEN ->
  CLOSED (the existing lifecycle already means "no new joins"), which
  also makes repeated draws impossible; ``active_generation`` on the
  exchange is the authoritative pointer readers use — never "the newest
  generation found".
- ``get_my_assignment`` returns a deliberately narrow DTO for the
  caller's own assignment only.
- ``get_assigned_recipient_wishlist`` is the single scoped exception
  that lets a giver read their assigned recipient's wishlist.

No method returns the complete giver->recipient mapping — not to
participants and not to the organizer.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from matching.constraints import active_participant_ids
from matching.errors import InfeasibleMatchingError
from matching.initial_draw import initial_draw
from matching.validate import validate_matching
from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    Participant,
    ParticipantStatus,
    Wishlist,
)
from repositories import (
    AssignmentRepository,
    ConsistencyError,
    ExchangeRepository,
    NotFoundError,
    NotificationRepository,
    ParticipantRepository,
    PendingRecoveryRepository,
    RestrictionRepository,
    UnitOfWork,
    UserRepository,
    VersionConflictError,
    WishlistRepository,
)

from ._authz import require_joined_participant, require_organizer
from ._email import EmailSender
from ._notify import announce_assignment_changes, announce_draw_complete
from .errors import (
    AssignmentsUnavailableError,
    ConcurrentModificationError,
    DrawAlreadyExistsError,
    ExchangeNotFoundError,
    InfeasibleDrawError,
    InvalidLifecycleTransitionError,
    NoActiveGenerationError,
    OrphanedGenerationError,
    RecoveryPendingError,
)


@dataclass(frozen=True)
class MyAssignment:
    """Participant-safe view of the caller's own assignment.

    Contains only what the giver needs: which generation is active and
    who their recipient is. It deliberately omits the giver id (it is the
    caller), the full mapping, and internal engine fields.
    """

    exchange_id: str
    generation: int
    recipient_participant_id: str


class AssignmentService:
    def __init__(
        self,
        *,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        restrictions: RestrictionRepository,
        assignments: AssignmentRepository,
        wishlists: WishlistRepository,
        unit_of_work: UnitOfWork | None = None,
        proposals: PendingRecoveryRepository | None = None,
        notifications: NotificationRepository | None = None,
        users: UserRepository | None = None,
        email_sender: EmailSender | None = None,
    ) -> None:
        self._exchanges = exchanges
        self._participants = participants
        self._restrictions = restrictions
        self._assignments = assignments
        self._wishlists = wishlists
        self._uow = unit_of_work
        self._proposals = proposals
        self._notifications = notifications
        self._users = users
        self._email_sender = email_sender

    # -- organizer: initial draw ----------------------------------------------

    def run_initial_draw(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        seed: int | None = None,
    ) -> Exchange:
        """Run the Phase 2 initial draw and persist generation 1.

        Organizer-only; requires OPEN status and no existing assignment
        data. Returns the updated exchange (status CLOSED,
        ``active_generation`` set). Raises before any persistence on
        infeasible input — a failed draw never disturbs stored state.

        ``seed`` exists for deterministic tests and internal
        reproducibility only. The future public HTTP endpoint MUST NOT
        accept a user-controlled seed — it is not a product feature.
        """
        exchange = self._require_exchange(exchange_id)
        require_organizer(exchange, actor_user_id)
        if exchange.status is not ExchangeStatus.OPEN:
            raise InvalidLifecycleTransitionError(
                f"initial draw requires an OPEN exchange, got "
                f"{exchange.status.value!r}"
            )
        if exchange.active_generation is not None:
            raise DrawAlreadyExistsError(
                f"exchange {exchange_id!r} already has active assignment "
                f"generation {exchange.active_generation}"
            )
        # Orphan detection: an unset active_generation does NOT prove no
        # draw was ever attempted — a previous run may have persisted a
        # generation and then failed before activating it. Never
        # overwrite or silently adopt such data.
        if self._assignments.list_generations(exchange_id):
            raise OrphanedGenerationError(
                f"exchange {exchange_id!r} has stored assignment "
                "generation(s) but no active_generation pointer; manual "
                "reconciliation is required before a new draw"
            )

        generation = 1
        participants = self._participants.list_by_exchange(exchange_id)
        restrictions = self._restrictions.list_by_exchange(exchange_id)

        try:
            produced = initial_draw(
                exchange_id,
                participants,
                restrictions,
                generation=generation,
                seed=seed,
            )
        except (InfeasibleMatchingError, ValueError, TypeError) as exc:
            raise InfeasibleDrawError(
                f"initial draw failed for exchange {exchange_id!r}: "
                f"{exc}"
            ) from exc

        # Independent re-validation gate before anything is persisted.
        # initial_draw already validates internally; this explicit pass
        # guards the persistence boundary against engine regressions.
        active_ids = active_participant_ids(participants)
        validate_matching(
            produced,
            exchange_id=exchange_id,
            generation=generation,
            active_participant_ids=active_ids,
            restrictions=restrictions,
        )

        # Atomic whole-generation write + activation. With a UnitOfWork
        # both land in ONE transaction (DynamoDB: single
        # TransactWriteItems); without one they remain two writes with
        # the documented orphan window.
        updated = replace(
            exchange,
            status=ExchangeStatus.CLOSED,
            active_generation=generation,
            version=exchange.version + 1,
        )
        try:
            if self._uow is not None:
                self._uow.assignments.replace_generation(
                    exchange_id, generation, produced
                )
                self._uow.exchanges.update(
                    updated, expected_version=exchange.version
                )
                self._uow.commit()
            else:
                self._assignments.replace_generation(
                    exchange_id, generation, produced
                )
                self._exchanges.update(
                    updated, expected_version=exchange.version
                )
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during the draw; "
                "the exchange update was rejected"
                + (
                    ""
                    if self._uow is not None
                    else ". If assignments were persisted they are now "
                    "orphaned and require reconciliation before any retry"
                )
            ) from exc
        if self._notifications is not None:
            announce_draw_complete(
                notifications=self._notifications,
                participants=self._participants,
                exchange_id=exchange_id,
                generation=generation,
                users=self._users,
                sender=self._email_sender,
            )
        return updated

    # -- organizer: manual full redraw -----------------------------------------

    def run_redraw(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        seed: int | None = None,
    ) -> Exchange:
        """Organizer-only manual full redraw after a dropout whose
        recovery was rejected or could not produce a plan.

        Runs the standard initial-draw engine over the CURRENT JOINED
        roster as a brand-new generation. Previously stored generations
        are retained untouched — a redraw never erases or rewrites
        earlier revealed assignments; readers only ever see the
        ``active_generation`` pointer. Blocked while a recovery
        proposal is pending (approve/reject/retry first).

        ``seed`` exists for deterministic tests only; the HTTP layer
        must not accept it.
        """
        exchange = self._require_exchange(exchange_id)
        require_organizer(exchange, actor_user_id)
        if exchange.status not in (
            ExchangeStatus.CLOSED,
            ExchangeStatus.COMPLETED,
        ):
            raise InvalidLifecycleTransitionError(
                f"redraw requires a CLOSED or COMPLETED exchange, got "
                f"{exchange.status.value!r}"
            )
        if exchange.active_generation is None:
            raise NoActiveGenerationError(
                f"exchange {exchange_id!r} has no active assignment "
                "generation to redraw"
            )
        if self._proposals is not None:
            try:
                self._proposals.get_pending(exchange_id)
            except NotFoundError:
                pass
            else:
                raise RecoveryPendingError(
                    f"exchange {exchange_id!r} has a pending recovery "
                    "proposal; resolve it before redrawing"
                )

        previous_generation = exchange.active_generation
        stored = self._assignments.list_generations(exchange_id)
        generation = max([previous_generation, *stored]) + 1
        participants = self._participants.list_by_exchange(exchange_id)
        restrictions = self._restrictions.list_by_exchange(exchange_id)

        try:
            produced = initial_draw(
                exchange_id,
                participants,
                restrictions,
                generation=generation,
                seed=seed,
            )
        except (InfeasibleMatchingError, ValueError, TypeError) as exc:
            raise InfeasibleDrawError(
                f"redraw failed for exchange {exchange_id!r}: {exc}"
            ) from exc

        active_ids = active_participant_ids(participants)
        validate_matching(
            produced,
            exchange_id=exchange_id,
            generation=generation,
            active_participant_ids=active_ids,
            restrictions=restrictions,
        )

        updated = replace(
            exchange,
            active_generation=generation,
            version=exchange.version + 1,
        )
        try:
            if self._uow is not None:
                self._uow.assignments.replace_generation(
                    exchange_id, generation, produced
                )
                self._uow.exchanges.update(
                    updated, expected_version=exchange.version
                )
                self._uow.commit()
            else:
                self._assignments.replace_generation(
                    exchange_id, generation, produced
                )
                self._exchanges.update(
                    updated, expected_version=exchange.version
                )
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during the redraw; "
                "the exchange update was rejected"
                + (
                    ""
                    if self._uow is not None
                    else ". If assignments were persisted they are now "
                    "orphaned and require reconciliation before any retry"
                )
            ) from exc
        if self._notifications is not None:
            announce_assignment_changes(
                notifications=self._notifications,
                participants=self._participants,
                assignments=self._assignments,
                exchange_id=exchange_id,
                previous_generation=previous_generation,
                new_assignments=tuple(produced),
                users=self._users,
                sender=self._email_sender,
            )
        return updated

    # -- participant-facing reads ----------------------------------------------

    def get_my_assignment(
        self, exchange_id: str, *, actor_user_id: str
    ) -> MyAssignment | None:
        """Return the caller's own assignment in the active generation.

        ``None`` when no draw has run or the caller has no assignment.
        JOINED participants only; dropped/removed participants and
        outsiders are denied. Never exposes other participants' pairs.
        """
        exchange = self._require_exchange(exchange_id)
        participant = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        assignment = self._active_assignment(exchange, participant)
        if assignment is None:
            return None
        recipient = self._participants.get(
            exchange_id, assignment.recipient_id
        )
        return MyAssignment(
            exchange_id=exchange_id,
            generation=exchange.active_generation,
            recipient_participant_id=recipient.participant_id,
        )

    def get_assigned_recipient_wishlist(
        self, exchange_id: str, *, actor_user_id: str
    ) -> Wishlist | None:
        """Return the wishlist of the caller's assigned recipient.

        This is the ONLY cross-participant read: it resolves the actor's
        own active assignment internally — no recipient ID is accepted —
        and returns ``None`` when no assignment or no wishlist exists.
        """
        exchange = self._require_exchange(exchange_id)
        participant = require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )
        assignment = self._active_assignment(exchange, participant)
        if assignment is None:
            return None
        try:
            return self._wishlists.get_for_participant(
                exchange_id, assignment.recipient_id
            )
        except NotFoundError:
            return None

    # -- internals ---------------------------------------------------------------

    def _active_assignment(
        self, exchange: Exchange, participant: Participant
    ) -> Assignment | None:
        """Return the participant's assignment in the ACTIVE generation,
        but only if that generation is consistent with the current
        JOINED roster.

        Consistency rule: the generation's giver set AND recipient set
        must both equal the current JOINED participant-id set exactly.
        After a dropout — pending approval, rejected, infeasible, or
        failed recovery — the stored generation still covers the dropped
        participant, so reads fail closed with
        ``AssignmentsUnavailableError`` until a consistent generation is
        activated. No fallback to other generations, no auto-repair,
        and no participant-identifying detail in the error.
        """
        generation = exchange.active_generation
        if generation is None:
            return None
        try:
            stored = self._assignments.get_generation(
                exchange.exchange_id, generation
            )
        except NotFoundError:
            raise AssignmentsUnavailableError(
                f"assignments for exchange {exchange.exchange_id!r} are "
                "temporarily unavailable pending recovery"
            ) from None
        joined_ids = {
            p.participant_id
            for p in self._participants.list_by_exchange(exchange.exchange_id)
            if p.participation_status is ParticipantStatus.JOINED
        }
        givers = {a.giver_id for a in stored}
        recipients = {a.recipient_id for a in stored}
        if givers != joined_ids or recipients != joined_ids:
            raise AssignmentsUnavailableError(
                f"assignments for exchange {exchange.exchange_id!r} are "
                "temporarily unavailable pending recovery"
            )
        return self._assignments.get_for_giver(
            exchange.exchange_id, generation, participant.participant_id
        )

    def _require_exchange(self, exchange_id: str) -> Exchange:
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

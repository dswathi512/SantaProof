"""Recovery application service.

Orchestrates participant dropout and assignment recovery on top of the
approved Phase 3 engine — the engine is invoked, never reimplemented.

Workflow (``request_dropout``):
1. Resolve the actor's JOINED participant record (no target IDs accepted).
2. Snapshot the active generation, roster, restrictions (trusted internal
   repository read — participant-facing authorization is unchanged) and
   gift progress.
3. Run ``plan_recovery`` while the dropout is still JOINED — the engine
   contract requires the pre-dropout roster.
4. Mark the participant DROPPED_OUT regardless of plan outcome.
5. No approval required -> validate + persist the new generation and
   activate it via CAS on ``Exchange.version``.
   Approval required -> store a private pending proposal; the active
   generation is untouched until the organizer approves.

Pending proposals live in a per-instance in-memory store: they are never
persisted as generations, never exposed through public methods, and are
invalidated by any roster/version/generation drift (stale -> reject +
require recalculation via ``retry_recovery``).

Cross-repository atomicity is NOT claimed: generation persistence and
the exchange activation are separate writes, exactly as in the initial
draw. A conflict between them leaves a detectable orphaned generation.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime

from matching.errors import InvalidMatchingError
from models import (
    Exchange,
    ExchangeStatus,
    GiftProgress,
    Participant,
    ParticipantStatus,
    RecoveryResult,
    RecoveryStatus,
    Restriction,
)
from recovery import plan_recovery
from recovery.internal import RecoveryPlan
from recovery.recovery_engine import _RecoveryFailed
from repositories import (
    AssignmentRepository,
    ExchangeRepository,
    GiftProgressRepository,
    NotFoundError,
    ParticipantRepository,
    RestrictionRepository,
    VersionConflictError,
    WishlistRepository,
)

from .errors import (
    ConcurrentModificationError,
    ExchangeNotFoundError,
    InvalidLifecycleTransitionError,
    NoActiveGenerationError,
    NoPendingRecoveryError,
    OrphanedGenerationError,
    RecoveryComputationError,
    RecoveryPendingError,
    StaleProposalError,
    UnauthorizedError,
)

_RECOVERABLE_STATUSES = frozenset(
    {ExchangeStatus.CLOSED, ExchangeStatus.COMPLETED}
)


@dataclass(frozen=True)
class _PendingProposal:
    """Private approval-pending recovery plan. Contains the mapping —
    never leave the service layer."""

    exchange_id: str
    dropped_participant_id: str
    base_version: int
    base_generation: int
    roster_signature: tuple
    plan: RecoveryPlan
    result: RecoveryResult
    created_at: datetime


def _roster_signature(
    participants: tuple[Participant, ...],
    restrictions: tuple[Restriction, ...],
    gifts: tuple[GiftProgress, ...],
) -> tuple:
    """Hashable fingerprint of everything a pending proposal depends on:
    participant roster (ids + statuses), directed restrictions, and gift
    metadata. Any drift invalidates the proposal."""
    roster = tuple(
        sorted(
            (p.participant_id, p.participation_status.value)
            for p in participants
        )
    )
    restr = tuple(
        sorted((r.giver_id, r.recipient_id) for r in restrictions)
    )
    gift = tuple(
        sorted(
            (
                g.giver_id,
                g.status.value,
                g.transferability.value if g.transferability else None,
                g.category,
                tuple(g.compatible_categories or ()),
                g.personalized,
            )
            for g in gifts
        )
    )
    return (roster, restr, gift)


def _plan_result(plan: RecoveryPlan, *, approved: bool = False) -> RecoveryResult:
    """Organizer-safe result derived from a plan — never the mapping."""
    return RecoveryResult(
        status=(
            RecoveryStatus.SUCCESS
            if approved or not plan.requires_organizer_approval
            else RecoveryStatus.REQUIRES_APPROVAL
        ),
        generation=plan.generation,
        privacy_risk=plan.privacy_risk,
        purchase_disruption=plan.purchase_disruption,
        changed_count=plan.changed_count,
        gift_issues=list(plan.gift_issues),
        privacy_exceptions=list(plan.privacy_exceptions),
        requires_organizer_approval=plan.requires_organizer_approval,
    )


class RecoveryService:
    def __init__(
        self,
        *,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        restrictions: RestrictionRepository,
        assignments: AssignmentRepository,
        wishlists: WishlistRepository,
        gifts: GiftProgressRepository,
    ) -> None:
        self._exchanges = exchanges
        self._participants = participants
        self._restrictions = restrictions
        self._assignments = assignments
        self._wishlists = wishlists
        self._gifts = gifts
        # Per-instance pending proposals (local phase; a durable store is
        # an AWS-phase concern). Keyed by exchange_id — at most one
        # pending recovery per exchange.
        self._pending: dict[str, _PendingProposal] = {}

    # -- participant-facing ----------------------------------------------------

    def request_dropout(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        seed: int | None = None,
    ) -> RecoveryResult:
        """Drop out and recover. Participant-facing: the actor's own
        JOINED record is resolved internally; no target ID is accepted.

        The participant is marked DROPPED_OUT even when no valid plan
        exists — the dropout itself always stands. Returns an
        organizer-safe ``RecoveryResult`` (no mapping). ``seed`` is for
        deterministic tests only; the HTTP layer must not accept it.
        """
        exchange = self._require_exchange(exchange_id)
        participant = self._require_joined_participant(
            exchange_id, actor_user_id
        )
        self._require_recoverable(exchange)
        if exchange_id in self._pending:
            raise RecoveryPendingError(
                f"exchange {exchange_id!r} already has a pending "
                "recovery proposal awaiting organizer approval"
            )

        generation = exchange.active_generation
        participants = self._participants.list_by_exchange(exchange_id)
        assignments = self._assignments.get_generation(
            exchange_id, generation
        )
        restrictions = self._restrictions.list_by_exchange(exchange_id)
        gifts = self._gifts.list_by_exchange(exchange_id)

        try:
            plan = plan_recovery(
                exchange_id=exchange_id,
                participants=participants,
                assignments=assignments,
                restrictions=restrictions,
                dropped_participant_id=participant.participant_id,
                gift_progress=gifts,
                seed=seed,
                exchange_version=exchange.version,
            )
        except _RecoveryFailed as failure:
            # Dropout stands; old generation stays active.
            self._participants.update_status(
                exchange_id, participant.participant_id,
                ParticipantStatus.DROPPED_OUT,
            )
            return failure.result
        except (TypeError, ValueError, InvalidMatchingError) as exc:
            raise RecoveryComputationError(
                f"recovery could not be computed for exchange "
                f"{exchange_id!r}"
            ) from exc

        # Post-drop roster signature: this is the state that must remain
        # stable while a proposal awaits approval.
        post_drop = tuple(
            replace(p, participation_status=ParticipantStatus.DROPPED_OUT)
            if p.participant_id == participant.participant_id else p
            for p in participants
        )
        signature = _roster_signature(post_drop, restrictions, gifts)

        self._participants.update_status(
            exchange_id, participant.participant_id,
            ParticipantStatus.DROPPED_OUT,
        )

        if plan.requires_organizer_approval:
            result = _plan_result(plan)
            self._pending[exchange_id] = _PendingProposal(
                exchange_id=exchange_id,
                dropped_participant_id=participant.participant_id,
                base_version=exchange.version,
                base_generation=generation,
                roster_signature=signature,
                plan=plan,
                result=result,
                created_at=datetime.now(UTC),
            )
            return result

        self._activate(exchange, plan, expected_version=exchange.version)
        return _plan_result(plan)

    # -- organizer-facing --------------------------------------------------------

    def approve_recovery(
        self, exchange_id: str, *, actor_user_id: str
    ) -> RecoveryResult:
        """Approve the pending proposal and activate its generation.

        Organizer-only. Rejects stale proposals (version, active
        generation, or roster/restriction/gift drift) — the proposal is
        discarded and recalculation via ``retry_recovery`` is required.
        """
        exchange = self._require_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        proposal = self._pending.get(exchange_id)
        if proposal is None:
            raise NoPendingRecoveryError(
                f"no pending recovery proposal for exchange {exchange_id!r}"
            )
        self._require_fresh(exchange, proposal)
        self._activate(exchange, proposal.plan,
                       expected_version=exchange.version)
        del self._pending[exchange_id]
        return _plan_result(proposal.plan, approved=True)

    def reject_recovery(
        self, exchange_id: str, *, actor_user_id: str
    ) -> None:
        """Reject the pending proposal. The old generation stays active
        and the participant remains DROPPED_OUT; the exchange returns to
        a stable state and a fresh plan can be computed via
        ``retry_recovery``."""
        exchange = self._require_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        if exchange_id not in self._pending:
            raise NoPendingRecoveryError(
                f"no pending recovery proposal for exchange {exchange_id!r}"
            )
        del self._pending[exchange_id]

    def retry_recovery(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        participant_id: str,
        seed: int | None = None,
    ) -> RecoveryResult:
        """Recompute recovery for an already-dropped participant
        (organizer-only). Used after a rejected proposal or a failed
        plan. The engine requires the dropout as JOINED, so a synthetic
        JOINED view of that participant is supplied for computation
        only — persisted state is never altered by it."""
        exchange = self._require_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        self._require_recoverable(exchange)
        if exchange_id in self._pending:
            raise RecoveryPendingError(
                f"exchange {exchange_id!r} already has a pending "
                "recovery proposal awaiting organizer approval"
            )
        generation = exchange.active_generation

        roster = self._participants.list_by_exchange(exchange_id)
        target = None
        engine_participants = []
        for p in roster:
            if p.participant_id == participant_id:
                target = p
                engine_participants.append(
                    replace(p, participation_status=ParticipantStatus.JOINED)
                )
            else:
                engine_participants.append(p)
        if target is None:
            raise NoPendingRecoveryError(
                f"participant {participant_id!r} not found in exchange "
                f"{exchange_id!r}"
            )
        if target.participation_status is not ParticipantStatus.DROPPED_OUT:
            raise InvalidLifecycleTransitionError(
                f"participant {participant_id!r} is "
                f"{target.participation_status.value!r}; retry_recovery "
                "requires a DROPPED_OUT participant"
            )

        assignments = self._assignments.get_generation(
            exchange_id, generation
        )
        restrictions = self._restrictions.list_by_exchange(exchange_id)
        gifts = self._gifts.list_by_exchange(exchange_id)

        try:
            plan = plan_recovery(
                exchange_id=exchange_id,
                participants=engine_participants,
                assignments=assignments,
                restrictions=restrictions,
                dropped_participant_id=participant_id,
                gift_progress=gifts,
                seed=seed,
                exchange_version=exchange.version,
            )
        except _RecoveryFailed as failure:
            return failure.result
        except (TypeError, ValueError, InvalidMatchingError) as exc:
            raise RecoveryComputationError(
                f"recovery could not be computed for exchange "
                f"{exchange_id!r}"
            ) from exc

        signature = _roster_signature(roster, restrictions, gifts)
        if plan.requires_organizer_approval:
            result = _plan_result(plan)
            self._pending[exchange_id] = _PendingProposal(
                exchange_id=exchange_id,
                dropped_participant_id=participant_id,
                base_version=exchange.version,
                base_generation=generation,
                roster_signature=signature,
                plan=plan,
                result=result,
                created_at=datetime.now(UTC),
            )
            return result

        self._activate(exchange, plan, expected_version=exchange.version)
        return _plan_result(plan)

    # -- internals ---------------------------------------------------------------

    def _activate(
        self, exchange: Exchange, plan: RecoveryPlan, *, expected_version: int
    ) -> None:
        """Persist the plan's generation, then CAS-activate it.

        Generation is written first (atomic, validated bijection); the
        exchange update is the commit point. A version conflict leaves
        an orphaned generation — detectable via ``list_generations``.
        """
        if plan.generation in self._assignments.list_generations(
            exchange.exchange_id
        ):
            raise OrphanedGenerationError(
                f"generation {plan.generation} already stored for "
                f"exchange {exchange.exchange_id!r} but is not the "
                "active generation; reconciliation required"
            )
        self._assignments.replace_generation(
            exchange.exchange_id, plan.generation, plan.assignments
        )
        updated = replace(
            exchange,
            active_generation=plan.generation,
            version=exchange.version + 1,
        )
        try:
            self._exchanges.update(
                updated, expected_version=expected_version
            )
        except VersionConflictError as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange.exchange_id!r} changed during "
                "recovery activation; persisted generation may be "
                "orphaned and requires reconciliation"
            ) from exc

    def _require_fresh(
        self, exchange: Exchange, proposal: _PendingProposal
    ) -> None:
        """Stale-proposal check: exchange version, active generation,
        and the full roster/restriction/gift signature must all match
        the state the plan was computed from."""
        stale = (
            exchange.version != proposal.base_version
            or exchange.active_generation != proposal.base_generation
        )
        if not stale:
            participants = self._participants.list_by_exchange(
                exchange.exchange_id
            )
            restrictions = self._restrictions.list_by_exchange(
                exchange.exchange_id
            )
            gifts = self._gifts.list_by_exchange(exchange.exchange_id)
            stale = (
                _roster_signature(participants, restrictions, gifts)
                != proposal.roster_signature
            )
        if stale:
            del self._pending[exchange.exchange_id]
            raise StaleProposalError(
                f"recovery proposal for exchange {exchange.exchange_id!r} "
                "is stale (roster, version, or generation changed); "
                "recalculate via retry_recovery"
            )

    def _require_exchange(self, exchange_id: str) -> Exchange:
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

    @staticmethod
    def _require_organizer(exchange: Exchange, actor_user_id: str) -> None:
        if exchange.organizer_id != actor_user_id:
            raise UnauthorizedError(
                f"user {actor_user_id!r} is not the organizer of exchange "
                f"{exchange.exchange_id!r}"
            )

    def _require_recoverable(self, exchange: Exchange) -> None:
        if exchange.active_generation is None:
            raise NoActiveGenerationError(
                f"exchange {exchange.exchange_id!r} has no active "
                "assignment generation to recover"
            )
        if exchange.status not in _RECOVERABLE_STATUSES:
            raise InvalidLifecycleTransitionError(
                f"recovery requires a CLOSED or COMPLETED exchange, got "
                f"{exchange.status.value!r}"
            )

    def _require_joined_participant(
        self, exchange_id: str, actor_user_id: str
    ) -> Participant:
        """Resolve the actor's JOINED participant record — same rule as
        the other services: no organizer bypass, no target IDs."""
        for p in self._participants.list_by_exchange(exchange_id):
            if p.user_id == actor_user_id:
                if p.participation_status is ParticipantStatus.JOINED:
                    return p
                raise UnauthorizedError(
                    f"participant {p.participant_id!r} is "
                    f"{p.participation_status.value!r} and may not "
                    "initiate recovery"
                )
        raise UnauthorizedError(
            f"user {actor_user_id!r} is not a participant of exchange "
            f"{exchange_id!r}"
        )

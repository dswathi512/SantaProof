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

from dataclasses import replace
from datetime import UTC, datetime

from matching.errors import InvalidMatchingError
from models import (
    Exchange,
    ExchangeStatus,
    GiftProgress,
    Participant,
    ParticipantRecoveryOutcome,
    ParticipantStatus,
    RecoveryProposal,
    RecoveryProposalStatus,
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
    NotificationRepository,
    ParticipantRepository,
    PendingRecoveryRepository,
    RestrictionRepository,
    UnitOfWork,
    UserRepository,
    VersionConflictError,
    WishlistRepository,
)
from repositories.dynamodb.proposals import proposal_id_for_attempt
from repositories.dynamodb.unit_of_work import ConsistencyError

from ._authz import require_joined_participant, require_organizer
from ._email import EmailSender
from ._notify import (
    announce_assignment_changes,
    announce_organizer_review,
    announce_recovery_proposed,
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
)

_RECOVERABLE_STATUSES = frozenset(
    {ExchangeStatus.CLOSED, ExchangeStatus.COMPLETED}
)


def _as_tuples(value):
    """Recursively convert lists to tuples so a persisted signature
    compares equal to the freshly computed one."""
    if isinstance(value, (list, tuple)):
        return tuple(_as_tuples(v) for v in value)
    return value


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
        proposals: PendingRecoveryRepository,
        unit_of_work: UnitOfWork | None = None,
        notifications: NotificationRepository | None = None,
        users: UserRepository | None = None,
        email_sender: EmailSender | None = None,
    ) -> None:
        self._exchanges = exchanges
        self._participants = participants
        self._restrictions = restrictions
        self._assignments = assignments
        self._wishlists = wishlists
        self._gifts = gifts
        self._proposals = proposals
        self._unit_of_work = unit_of_work
        self._notifications = notifications
        self._users = users
        self._email_sender = email_sender

    # -- participant-facing ----------------------------------------------------

    def request_dropout(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        seed: int | None = None,
    ) -> ParticipantRecoveryOutcome:
        """Drop out and recover. Participant-facing: the actor's own
        JOINED record is resolved internally; no target ID is accepted.

        The participant is marked DROPPED_OUT even when no valid plan
        exists — the dropout itself always stands. Returns a
        ``ParticipantRecoveryOutcome`` — status and generation only,
        never recovery diagnostics (those stay organizer-only on
        ``RecoveryResult``). ``seed`` is for deterministic tests only;
        the HTTP layer must not accept it.
        """
        exchange = self._require_exchange(exchange_id)
        participant = self._require_joined_participant(
            exchange_id, actor_user_id
        )
        self._require_recoverable(exchange)
        if self._has_pending(exchange_id):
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
            # Dropout stands; old generation stays active. The organizer
            # must intervene (retry or redraw) — alert them, in-app and
            # by email where configured. Content stays aggregate-safe.
            self._participants.update_status(
                exchange_id, participant.participant_id,
                ParticipantStatus.DROPPED_OUT,
            )
            self._notify_organizer_review(
                exchange=exchange,
                generation=generation,
                event_key=(
                    f"recovery_attention:{exchange_id}:"
                    f"{participant.participant_id}"
                ),
            )
            return ParticipantRecoveryOutcome(
                status=failure.result.status,
                generation=failure.result.generation,
            )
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

        if plan.requires_organizer_approval:
            result = self._commit_dropout(
                exchange=exchange,
                participant_id=participant.participant_id,
                generation=generation,
                roster_signature=signature,
                plan=plan,
            )
        else:
            self._commit_activation(
                exchange=exchange,
                participant_id=participant.participant_id,
                generation=plan.generation,
                assignments=plan.assignments,
            )
            result = _plan_result(plan)
        return ParticipantRecoveryOutcome(
            status=result.status, generation=result.generation
        )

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
        proposal = self._pending_proposal(exchange_id)
        self._require_fresh(exchange, proposal)
        self._commit_approval(exchange, proposal)
        return replace(
            proposal.result, status=RecoveryStatus.SUCCESS
        )

    def reject_recovery(
        self, exchange_id: str, *, actor_user_id: str
    ) -> None:
        """Reject the pending proposal. The old generation stays active
        and the participant remains DROPPED_OUT; the exchange returns to
        a stable state and a fresh plan can be computed via
        ``retry_recovery``."""
        exchange = self._require_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)
        proposal = self._pending_proposal(exchange_id)
        uow = self._unit_of_work
        if uow is None:
            self._proposals.transition_status(
                exchange_id,
                proposal.proposal_id,
                RecoveryProposalStatus.REJECTED,
            )
            return
        try:
            with uow:
                uow.proposals.transition_status(
                    exchange_id,
                    proposal.proposal_id,
                    RecoveryProposalStatus.REJECTED,
                )
                uow.commit()
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during recovery "
                "rejection; no changes were persisted"
            ) from exc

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
        if self._has_pending(exchange_id):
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
            proposal = self._store_proposal(
                exchange_id=exchange_id,
                dropped_participant_id=participant_id,
                base_version=exchange.version,
                base_generation=generation,
                roster_signature=signature,
                plan=plan,
                roster_version=exchange.roster_version,
            )
            return proposal.result

        self._commit_activation(
            exchange=exchange,
            participant_id=None,
            generation=plan.generation,
            assignments=plan.assignments,
            bump_roster=False,
        )
        return _plan_result(plan)

    # -- organizer-facing proposal visibility -------------------------------------

    def get_proposal_status(
        self, exchange_id: str, *, actor_user_id: str
    ) -> dict:
        """Organizer-safe view of recovery proposal state.

        Returns ``{"pending": <summary>|None, "history": [...]}``.
        Both entries are metadata-only projections — proposal IDs,
        lifecycle status, timestamps and the organizer-safe
        ``RecoveryResult``. Assignment mappings, roster signatures and
        plan internals are NEVER included. Participants are denied:
        proposal data is organizer-only."""
        exchange = self._require_exchange(exchange_id)
        self._require_organizer(exchange, actor_user_id)

        pending = None
        try:
            proposal = self._proposals.get_pending(exchange_id)
        except NotFoundError:
            pass
        else:
            pending = {
                "proposal_id": proposal.proposal_id,
                "attempt": proposal.attempt,
                "status": proposal.status.value,
                "dropped_participant_id": proposal.dropped_participant_id,
                "base_generation": proposal.base_generation,
                "plan_generation": proposal.plan_generation,
                "changed_count": proposal.changed_count,
                "privacy_risk": proposal.privacy_risk.value,
                "purchase_disruption": proposal.purchase_disruption.value,
                "requires_organizer_approval": (
                    proposal.requires_organizer_approval
                ),
                "result": proposal.result.to_dict(),
                "created_at": proposal.created_at.isoformat(),
            }

        history = [
            s.to_dict() for s in self._proposals.list_history(exchange_id)
        ]
        return {"pending": pending, "history": history}

    # -- internals ---------------------------------------------------------------

    def _activate(
        self,
        exchange: Exchange,
        *,
        generation: int,
        assignments: tuple,
        expected_version: int,
        expected_roster_version: int | None = None,
    ) -> None:
        """Persist the plan's generation, then CAS-activate it.

        Generation is written first (atomic, validated bijection); the
        exchange update is the commit point. A version conflict leaves
        an orphaned generation — detectable via ``list_generations``.
        Only used when no UnitOfWork is configured; the UoW paths commit
        generation + activation + proposal transition in one transaction.
        """
        if generation in self._assignments.list_generations(
            exchange.exchange_id
        ):
            raise OrphanedGenerationError(
                f"generation {generation} already stored for "
                f"exchange {exchange.exchange_id!r} but is not the "
                "active generation; reconciliation required"
            )
        self._assignments.replace_generation(
            exchange.exchange_id, generation, assignments
        )
        updated = replace(
            exchange,
            active_generation=generation,
            version=exchange.version + 1,
        )
        try:
            self._exchanges.update(
                updated,
                expected_version=expected_version,
                expected_roster_version=expected_roster_version,
            )
        except VersionConflictError as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange.exchange_id!r} changed during "
                "recovery activation; persisted generation may be "
                "orphaned and requires reconciliation"
            ) from exc

    def _require_fresh(
        self, exchange: Exchange, proposal: RecoveryProposal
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
                != _as_tuples(proposal.roster_signature)
            )
        if stale:
            self._proposals.transition_status(
                exchange.exchange_id,
                proposal.proposal_id,
                RecoveryProposalStatus.STALE,
            )
            raise StaleProposalError(
                f"recovery proposal for exchange {exchange.exchange_id!r} "
                "is stale (roster, version, or generation changed); "
                "recalculate via retry_recovery"
            )

    def _has_pending(self, exchange_id: str) -> bool:
        try:
            self._proposals.get_pending(exchange_id)
        except NotFoundError:
            return False
        return True

    def _pending_proposal(self, exchange_id: str) -> RecoveryProposal:
        try:
            return self._proposals.get_pending(exchange_id)
        except NotFoundError:
            raise NoPendingRecoveryError(
                f"no pending recovery proposal for exchange {exchange_id!r}"
            ) from None

    def _build_proposal(
        self,
        *,
        exchange_id: str,
        attempt: int,
        dropped_participant_id: str,
        base_version: int,
        base_generation: int,
        roster_signature: tuple,
        plan: RecoveryPlan,
        roster_version: int | None = None,
    ) -> RecoveryProposal:
        return RecoveryProposal(
            exchange_id=exchange_id,
            proposal_id=proposal_id_for_attempt(attempt),
            attempt=attempt,
            status=RecoveryProposalStatus.PENDING,
            dropped_participant_id=dropped_participant_id,
            base_version=base_version,
            base_generation=base_generation,
            roster_signature=roster_signature,
            plan_generation=plan.generation,
            assignments=plan.assignments,
            changed_count=plan.changed_count,
            privacy_risk=plan.privacy_risk,
            purchase_disruption=plan.purchase_disruption,
            gift_issues=plan.gift_issues,
            privacy_exceptions=plan.privacy_exceptions,
            requires_organizer_approval=plan.requires_organizer_approval,
            result=_plan_result(plan),
            created_at=datetime.now(UTC),
            roster_version=roster_version,
        )

    def _store_proposal(
        self,
        *,
        exchange_id: str,
        dropped_participant_id: str,
        base_version: int,
        base_generation: int,
        roster_signature: tuple,
        plan: RecoveryPlan,
        roster_version: int | None = None,
    ) -> RecoveryProposal:
        attempt = self._proposals.next_attempt(exchange_id)
        proposal = self._build_proposal(
            exchange_id=exchange_id,
            attempt=attempt,
            dropped_participant_id=dropped_participant_id,
            base_version=base_version,
            base_generation=base_generation,
            roster_signature=roster_signature,
            plan=plan,
            roster_version=roster_version,
        )
        uow = self._unit_of_work
        if uow is None:
            self._proposals.create(proposal, expected_attempt=attempt)
            exchange = self._exchanges.get(exchange_id)
            self._notify_proposal_pending(exchange, proposal)
            return proposal
        try:
            with uow:
                uow.proposals.create(proposal, expected_attempt=attempt)
                uow.commit()
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during recovery "
                "retry; no proposal was persisted"
            ) from exc
        exchange = self._exchanges.get(exchange_id)
        self._notify_proposal_pending(exchange, proposal)
        return proposal

    def _commit_dropout(
        self,
        *,
        exchange: Exchange,
        participant_id: str,
        generation: int,
        roster_signature: tuple,
        plan: RecoveryPlan,
    ) -> RecoveryResult:
        """Approval-required dropout: participant status, proposal
        create (proposal + STATE claim), and roster_version bump commit
        together when a UnitOfWork is configured."""
        exchange_id = exchange.exchange_id
        attempt = self._proposals.next_attempt(exchange_id)
        proposal = self._build_proposal(
            exchange_id=exchange_id,
            attempt=attempt,
            dropped_participant_id=participant_id,
            base_version=exchange.version,
            base_generation=generation,
            roster_signature=roster_signature,
            plan=plan,
            roster_version=exchange.roster_version + 1,
        )
        if self._unit_of_work is None:
            self._participants.update_status(
                exchange_id, participant_id, ParticipantStatus.DROPPED_OUT
            )
            self._proposals.create(proposal, expected_attempt=attempt)
            self._notify_proposal_pending(exchange, proposal)
            return proposal.result
        uow = self._unit_of_work
        try:
            with uow:
                uow.participants.update_status(
                    exchange_id, participant_id,
                    ParticipantStatus.DROPPED_OUT,
                )
                uow.proposals.create(
                    proposal, expected_attempt=attempt
                )
                uow.bump_roster_version(exchange_id)
                uow.commit()
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during dropout; "
                "no changes were persisted"
            ) from exc
        self._notify_proposal_pending(exchange, proposal)
        return proposal.result

    def _commit_activation(
        self,
        *,
        exchange: Exchange,
        participant_id: str | None,
        generation: int,
        assignments: tuple,
        bump_roster: bool = True,
    ) -> None:
        """Non-approval activation: generation save, activation CAS and
        (when ``participant_id`` is given) the dropout status commit
        together when a UnitOfWork is configured. ``bump_roster`` marks
        whether the operation changed recovery-relevant roster state —
        a dropout does, a retry on an already-dropped participant does
        not. The bump merges into the exchange update — no separate
        write."""
        exchange_id = exchange.exchange_id
        expected = exchange.version
        if generation in self._assignments.list_generations(exchange_id):
            raise OrphanedGenerationError(
                f"generation {generation} already stored for "
                f"exchange {exchange_id!r} but is not the "
                "active generation; reconciliation required"
            )
        if self._unit_of_work is None:
            if participant_id is not None:
                self._participants.update_status(
                    exchange_id, participant_id,
                    ParticipantStatus.DROPPED_OUT,
                )
            self._activate(
                exchange,
                generation=generation,
                assignments=assignments,
                expected_version=expected,
                expected_roster_version=exchange.roster_version,
            )
            self._announce(exchange_id, exchange.active_generation, assignments)
            return
        updated = replace(
            exchange,
            active_generation=generation,
            version=expected + 1,
        )
        uow = self._unit_of_work
        try:
            with uow:
                if participant_id is not None:
                    uow.participants.update_status(
                        exchange_id, participant_id,
                        ParticipantStatus.DROPPED_OUT,
                    )
                uow.assignments.replace_generation(
                    exchange_id, generation, assignments
                )
                uow.exchanges.update(
                    updated,
                    expected_version=expected,
                    expected_roster_version=exchange.roster_version,
                )
                if bump_roster:
                    uow.bump_roster_version(exchange_id)
                uow.commit()
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during recovery "
                "activation; no changes were persisted"
            ) from exc
        self._announce(exchange_id, exchange.active_generation, assignments)

    def _commit_approval(
        self, exchange: Exchange, proposal: RecoveryProposal
    ) -> None:
        """Approve a pending proposal: activate its encrypted
        generation, CAS the exchange, and resolve the proposal —
        atomically when a UnitOfWork is configured.

        Inside the transaction the proposal must still be PENDING with
        this exchange's pending pointer (``transition_status``
        conditions), the dropped participant must still be DROPPED_OUT
        (``check_participant_status``), and the exchange ``version`` /
        ``roster_version`` must match what the freshness check
        validated. Any drift cancels the whole transaction: no
        generation write, no activation, no transition."""
        exchange_id = exchange.exchange_id
        generation = proposal.plan_generation
        if generation in self._assignments.list_generations(exchange_id):
            raise OrphanedGenerationError(
                f"generation {generation} already stored for "
                f"exchange {exchange_id!r} but is not the "
                "active generation; reconciliation required"
            )
        updated = replace(
            exchange,
            active_generation=generation,
            version=exchange.version + 1,
        )
        uow = self._unit_of_work
        if uow is None:
            self._activate(
                exchange,
                generation=generation,
                assignments=proposal.assignments,
                expected_version=exchange.version,
                expected_roster_version=exchange.roster_version,
            )
            self._proposals.transition_status(
                exchange_id,
                proposal.proposal_id,
                RecoveryProposalStatus.ACTIVATED,
            )
            self._announce(
                exchange_id, proposal.base_generation, proposal.assignments
            )
            return
        try:
            with uow:
                uow.assignments.replace_generation(
                    exchange_id, generation, proposal.assignments
                )
                uow.exchanges.update(
                    updated,
                    expected_version=exchange.version,
                    expected_roster_version=exchange.roster_version,
                )
                uow.proposals.transition_status(
                    exchange_id,
                    proposal.proposal_id,
                    RecoveryProposalStatus.ACTIVATED,
                )
                uow.check_participant_status(
                    exchange_id,
                    proposal.dropped_participant_id,
                    ParticipantStatus.DROPPED_OUT,
                )
                uow.commit()
        except (VersionConflictError, ConsistencyError) as exc:
            raise ConcurrentModificationError(
                f"exchange {exchange_id!r} changed during recovery "
                "approval; no changes were persisted"
            ) from exc
        self._announce(
            exchange_id, proposal.base_generation, proposal.assignments
        )

    def _announce(
        self,
        exchange_id: str,
        previous_generation: int,
        new_assignments: tuple,
    ) -> None:
        """Post-commit participant alerts — only after the activation
        has succeeded. No-op when notifications are not wired."""
        if self._notifications is None:
            return
        announce_assignment_changes(
            notifications=self._notifications,
            participants=self._participants,
            assignments=self._assignments,
            exchange_id=exchange_id,
            previous_generation=previous_generation,
            new_assignments=new_assignments,
            users=self._users,
            sender=self._email_sender,
        )

    def _notify_proposal_pending(
        self, exchange: Exchange, proposal: RecoveryProposal
    ) -> None:
        """Post-commit alerts for a newly PENDING proposal: remaining
        JOINED participants learn a recovery is under review (never
        that a new assignment is ready), and the organizer is asked to
        act. Content stays aggregate-safe — no mapping, no identities."""
        if self._notifications is None:
            return
        exchange_id = exchange.exchange_id
        announce_recovery_proposed(
            notifications=self._notifications,
            participants=self._participants,
            exchange_id=exchange_id,
            generation=exchange.active_generation or proposal.base_generation,
            proposal_key=proposal.proposal_id,
            users=self._users,
            sender=self._email_sender,
        )
        announce_organizer_review(
            notifications=self._notifications,
            organizer_user_id=exchange.organizer_id,
            exchange_id=exchange_id,
            generation=exchange.active_generation or proposal.base_generation,
            event_key=f"organizer_review:{proposal.proposal_id}",
            users=self._users,
            sender=self._email_sender,
        )

    def _notify_organizer_review(
        self, exchange: Exchange, *, generation: int, event_key: str
    ) -> None:
        """Alert the organizer that recovery needs their intervention
        (e.g. no valid plan after a dropout)."""
        if self._notifications is None:
            return
        announce_organizer_review(
            notifications=self._notifications,
            organizer_user_id=exchange.organizer_id,
            exchange_id=exchange.exchange_id,
            generation=generation,
            event_key=event_key,
            users=self._users,
            sender=self._email_sender,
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
        require_organizer(exchange, actor_user_id)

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
        return require_joined_participant(
            self._participants, exchange_id, actor_user_id
        )

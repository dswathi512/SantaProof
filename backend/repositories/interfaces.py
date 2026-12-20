"""Repository interfaces.

Abstract contracts between application services and storage. Interfaces
are independent of any concrete implementation (in-memory today,
DynamoDB later). All methods raise the errors from ``repositories.errors``.

Scoping rules:
- Exchange-scoped entities take ``exchange_id`` explicitly.
- Participants, restrictions, wishlists, assignments and gift progress are
  always accessed within their exchange context.
- A repository never assumes an organizer is a participant or vice versa.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime

from models import (
    Assignment,
    Exchange,
    GiftProgress,
    IdentityLink,
    Notification,
    Participant,
    ParticipantStatus,
    RecoveryProposal,
    RecoveryProposalStatus,
    RecoveryProposalSummary,
    Restriction,
    User,
    Wishlist,
)


class UserRepository(ABC):
    """Stores user accounts."""

    @abstractmethod
    def add(self, user: User) -> None:
        """Store a new user. Raises ``DuplicateError`` if ``user_id`` exists."""

    @abstractmethod
    def get(self, user_id: str) -> User:
        """Return the user or raise ``NotFoundError``."""

    @abstractmethod
    def exists(self, user_id: str) -> bool:
        """Return whether a user with this ID exists."""


class IdentityLinkRepository(ABC):
    """Stores Cognito ``sub`` -> internal ``user_id`` links.

    This is the ONLY mapping between external authenticated identities
    and internal users. Email is never a key. Both directions are
    unique: one subject links to one user, one user links to one
    subject — conflicting links are rejected, never silently merged.
    """

    @abstractmethod
    def add(self, link: IdentityLink) -> None:
        """Store a new link. Raises ``DuplicateError`` if the subject
        is already linked and ``ConsistencyError`` if the user is
        already linked to a different subject."""

    @abstractmethod
    def get_by_subject(self, subject: str) -> IdentityLink:
        """Return the link for a Cognito subject or raise
        ``NotFoundError``."""

    @abstractmethod
    def get_for_user(self, user_id: str) -> IdentityLink:
        """Return the link for an internal user or raise
        ``NotFoundError``."""

    @abstractmethod
    def provision(self, user: User, link: IdentityLink) -> None:
        """Atomically persist a new ``User`` AND its ``IdentityLink``.

        This is the ONLY write path that may create both records
        together — it exists so identity provisioning can never leave
        an orphaned ``User`` (a user with no identity link) or a
        dangling link (a link to a missing user). Both uniqueness
        directions are enforced inside the same atomic operation.

        Idempotent for an identical pair: if the user, the subject
        link and the user link already exist consistently, the call
        succeeds as a no-op (safe retry). Any other pre-existing
        conflicting state raises ``ConsistencyError``; a duplicate
        subject raises ``DuplicateError``."""


class ExchangeRepository(ABC):
    """Stores exchanges. Organizer and participant roles are independent:
    this repository never assumes ``organizer_id`` is a participant."""

    @abstractmethod
    def add(self, exchange: Exchange) -> None:
        """Store a new exchange. Raises ``DuplicateError`` if ID exists."""

    @abstractmethod
    def get(self, exchange_id: str) -> Exchange:
        """Return the exchange or raise ``NotFoundError``."""

    @abstractmethod
    def update(
        self,
        exchange: Exchange,
        *,
        expected_version: int | None = None,
        expected_roster_version: int | None = None,
    ) -> None:
        """Replace a stored exchange. Raises ``NotFoundError`` if the ID is
        unknown. Does not upsert.

        When ``expected_version`` is given, the update is a compare-and-
        swap: the stored ``version`` must equal it, otherwise
        ``VersionConflictError`` is raised and nothing is written. This is
        the optimistic-concurrency token for lifecycle mutations.
        ``expected_roster_version`` applies the same check to
        ``roster_version`` — used to prove the recovery-relevant roster
        did not drift between a freshness check and the commit."""

    @abstractmethod
    def list_by_organizer(self, organizer_id: str) -> tuple[Exchange, ...]:
        """List exchanges organized by ``organizer_id``."""


class ParticipantRepository(ABC):
    """Stores exchange-scoped participant records."""

    @abstractmethod
    def add(self, participant: Participant) -> None:
        """Store a participant. Raises ``DuplicateError`` if the
        (exchange_id, participant_id) pair already exists."""

    @abstractmethod
    def get(self, exchange_id: str, participant_id: str) -> Participant:
        """Return the participant or raise ``NotFoundError``. Participants
        from other exchanges are invisible here."""

    @abstractmethod
    def list_by_exchange(self, exchange_id: str) -> tuple[Participant, ...]:
        """List all participants in an exchange."""

    @abstractmethod
    def list_by_user(self, user_id: str) -> tuple[Participant, ...]:
        """List the user's participant records across ALL exchanges
        (every status). Backed by the ``UserIdIndex`` GSI — never a
        table scan. Used for "my joined exchanges" listings; callers
        filter by ``participation_status`` as needed."""

    @abstractmethod
    def update_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> Participant:
        """Update a participant's status and return the updated record.
        Raises ``NotFoundError`` if unknown."""


class RestrictionRepository(ABC):
    """Stores directed forbidden-assignment restrictions per exchange.

    ``giver_id -> recipient_id`` forbids that pairing only; the reverse
    direction is unaffected.
    """

    @abstractmethod
    def add(self, restriction: Restriction) -> None:
        """Store a restriction. Raises ``DuplicateError`` if the identical
        directed pair already exists for the exchange."""

    @abstractmethod
    def list_by_exchange(self, exchange_id: str) -> tuple[Restriction, ...]:
        """List all restrictions for an exchange."""

    @abstractmethod
    def delete(
        self, exchange_id: str, giver_id: str, recipient_id: str
    ) -> None:
        """Remove the directed restriction ``giver_id -> recipient_id``.
        Raises ``NotFoundError`` if it does not exist."""


class WishlistRepository(ABC):
    """Stores participant wishlists.

    ``Wishlist`` has no ``exchange_id`` field and ``participant_id`` is
    only unique within an exchange, so every operation takes
    ``exchange_id`` explicitly. Implementations verify the participant
    belongs to that exchange.
    """

    @abstractmethod
    def save(self, wishlist: Wishlist, exchange_id: str) -> None:
        """Create or replace a participant's wishlist within
        ``exchange_id``. Raises ``NotFoundError`` if the participant is
        unknown in that exchange."""

    @abstractmethod
    def get_for_participant(
        self, exchange_id: str, participant_id: str
    ) -> Wishlist:
        """Return the participant's wishlist or raise ``NotFoundError``."""

    @abstractmethod
    def delete(self, exchange_id: str, participant_id: str) -> None:
        """Remove the participant's wishlist. Raises ``NotFoundError`` if
        no wishlist exists for that participant in the exchange."""

    @abstractmethod
    def list_by_exchange(self, exchange_id: str) -> tuple[Wishlist, ...]:
        """List wishlists belonging to participants of an exchange."""


class AssignmentRepository(ABC):
    """Stores complete assignment generations per exchange.

    A "generation" is a full giver->recipient mapping for one draw. All
    writes are whole-generation and atomic: a generation is either fully
    replaced or left untouched.
    """

    @abstractmethod
    def replace_generation(
        self,
        exchange_id: str,
        generation: int,
        assignments: Iterable[Assignment],
    ) -> None:
        """Atomically store a complete assignment generation.

        Validates the WHOLE set before storing: every assignment must
        belong to ``exchange_id``/``generation``, givers and recipients
        must each be unique, and the giver set must equal the recipient
        set (no partial mappings). On any failure the previously stored
        generation — and all other generations — remain untouched.
        Raises ``ConsistencyError`` for invalid sets, ``ValueError`` for
        malformed arguments.
        """

    @abstractmethod
    def get_generation(
        self, exchange_id: str, generation: int
    ) -> tuple[Assignment, ...]:
        """Return all assignments of a generation or raise ``NotFoundError``."""

    @abstractmethod
    def get_for_giver(
        self, exchange_id: str, generation: int, giver_id: str
    ) -> Assignment | None:
        """Return the assignment where ``giver_id`` is the giver, or None."""

    @abstractmethod
    def get_for_recipient(
        self, exchange_id: str, generation: int, recipient_id: str
    ) -> Assignment | None:
        """Return the assignment where ``recipient_id`` is the recipient,
        or None."""

    @abstractmethod
    def list_generations(self, exchange_id: str) -> tuple[int, ...]:
        """Return the sorted generation numbers stored for an exchange.
        Empty tuple when none exist. Used to detect orphaned generations
        that were persisted without an active-generation pointer."""


class GiftProgressRepository(ABC):
    """Stores per-giver gift progress within an exchange."""

    @abstractmethod
    def save(self, gift_progress: GiftProgress) -> None:
        """Create or update the gift progress for
        (exchange_id, giver_id)."""

    @abstractmethod
    def get(self, exchange_id: str, giver_id: str) -> GiftProgress:
        """Return the record or raise ``NotFoundError``."""

    @abstractmethod
    def list_by_exchange(self, exchange_id: str) -> tuple[GiftProgress, ...]:
        """List all gift progress records for an exchange."""


class NotificationRepository(ABC):
    """Stores in-app notifications keyed by ``(user_id, notification_id)``.

    Notifications are user-scoped (never exchange-scoped reads for
    other users) and carry only generic, participant-safe content.
    ``notification_id`` is deterministic per event so creation is
    idempotent: ``add`` raises ``DuplicateError`` for an existing ID
    and callers treat that as "already delivered".
    """

    @abstractmethod
    def add(self, notification: Notification) -> None:
        """Store a notification. Raises ``DuplicateError`` if the
        ``(user_id, notification_id)`` pair already exists."""

    @abstractmethod
    def list_for_user(self, user_id: str) -> tuple[Notification, ...]:
        """List the user's notifications, newest first."""

    @abstractmethod
    def mark_read(
        self, user_id: str, notification_id: str
    ) -> Notification:
        """Mark a notification read and return it. Raises
        ``NotFoundError`` when the pair does not exist."""


class PendingRecoveryRepository(ABC):
    """Durable store for recovery proposals.

    Proposals are keyed by ``(exchange_id, proposal_id)`` where
    ``proposal_id`` is attempt-scoped (``r0001``, ``r0002``, ...).
    A per-exchange ``STATE`` item tracks the single pending pointer and
    the next attempt number; at most one ``PENDING`` proposal may exist
    per exchange, enforced by conditional writes — never by service
    memory.

    Terminal statuses (``ACTIVATED``, ``REJECTED``, ``STALE``) are
    retained as audit history and are never deleted.
    """

    @abstractmethod
    def next_attempt(self, exchange_id: str) -> int:
        """Return the next attempt number for a new proposal
        (1 when no STATE item exists yet)."""

    @abstractmethod
    def create(
        self, proposal: RecoveryProposal, *, expected_attempt: int
    ) -> None:
        """Atomically persist a PENDING proposal, claim the pending slot
        and advance the attempt counter.

        Fails with ``ConsistencyError`` when a pending proposal already
        exists for the exchange, the attempt is stale, or the proposal
        identity already exists. ``expected_attempt`` must equal the
        value previously returned by ``next_attempt``."""

    @abstractmethod
    def get_pending(self, exchange_id: str) -> RecoveryProposal:
        """Return the exchange's PENDING proposal or raise
        ``NotFoundError`` when none exists."""

    @abstractmethod
    def get(
        self, exchange_id: str, proposal_id: str
    ) -> RecoveryProposal:
        """Return a proposal by ID or raise ``NotFoundError``."""

    @abstractmethod
    def list_history(self, exchange_id: str) -> tuple[RecoveryProposalSummary, ...]:
        """List metadata-only summaries for all proposals of an
        exchange, ordered by attempt. Terminal records are included —
        history is never deleted.

        Implementations must NOT decrypt proposal payloads for this
        method; the returned ``RecoveryProposalSummary`` type carries
        lifecycle and organizer-safe fields only and cannot be mistaken
        for a complete ``RecoveryProposal``."""

    @abstractmethod
    def transition_status(
        self,
        exchange_id: str,
        proposal_id: str,
        new_status: RecoveryProposalStatus,
        *,
        expected_status: RecoveryProposalStatus = RecoveryProposalStatus.PENDING,
        clear_pending: bool = True,
        resolved_at: datetime | None = None,
    ) -> RecoveryProposal:
        """Conditionally move a proposal ``expected_status`` ->
        ``new_status`` and return the updated record.

        When ``clear_pending`` is true the STATE pending pointer is
        cleared in the same atomic operation and must still reference
        this proposal. Raises ``NotFoundError`` for an unknown proposal
        and ``ConsistencyError`` when the status or pending-pointer
        condition fails (concurrent transition, stale proposal, or a
        pointer belonging to a different proposal)."""


class UnitOfWork(ABC):
    """Coordinates multiple repository mutations as one logical operation.

    Services inject a ``UnitOfWork`` when an operation must span
    repositories atomically. Mutating calls made through the exposed
    repository attributes are buffered until ``commit()``; ``abort()``
    discards them. Read calls pass through to the underlying store
    immediately.

    Atomicity is implementation-defined:

    - ``InMemoryUnitOfWork`` serializes application-level behavior for
      tests and local development. It does NOT provide cross-process,
      multi-instance, or database-level atomicity, and a failure partway
      through ``commit()`` can leave earlier buffered writes applied.
      Services must not rely on it for correctness under concurrency.
    - ``DynamoUnitOfWork`` (later phase) commits a single
      ``TransactWriteItems`` call, which IS atomic in DynamoDB.

    The exposed attributes are the transactional views — the same
    repository interfaces, but with writes buffered. ``users`` and
    ``identity_links`` are intentionally absent: user/identity
    provisioning is already atomic via ``IdentityLinkRepository.provision``.
    """

    exchanges: ExchangeRepository
    participants: ParticipantRepository
    restrictions: RestrictionRepository
    wishlists: WishlistRepository
    assignments: AssignmentRepository
    gifts: GiftProgressRepository
    proposals: PendingRecoveryRepository

    @abstractmethod
    def commit(self) -> None:
        """Apply all buffered mutations in order.

        On success the buffer is cleared. On failure the exception
        propagates; whether earlier buffered writes were applied is
        implementation-defined (see class docstring). Committing an
        empty buffer is a no-op; committing twice is a no-op."""

    @abstractmethod
    def abort(self) -> None:
        """Discard all buffered mutations without applying them.
        Always safe; aborting an empty buffer is a no-op."""

    @abstractmethod
    def bump_roster_version(self, exchange_id: str) -> None:
        """Buffer an increment of ``Exchange.roster_version``.

        Called by services whenever a buffered mutation changes
        recovery-relevant roster state (participants, restrictions,
        gift progress). Multiple bumps for the same exchange within one
        transaction collapse to a single increment. The bump is applied
        atomically with the other buffered writes on ``commit()``."""

    @abstractmethod
    def check_participant_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> None:
        """Buffer an assertion that the participant's
        ``participation_status`` equals ``status``.

        Evaluated against pre-transaction state when the buffered writes
        commit — the DynamoDB implementation emits a ``ConditionCheck``
        action inside the same ``TransactWriteItems``. Used by recovery
        approval to prove the dropped participant is still
        ``DROPPED_OUT``. Raises ``NotFoundError``/``ConsistencyError``
        semantics equivalent to a failed condition: the participant
        missing or in a different status cancels the whole commit."""

    def __enter__(self) -> UnitOfWork:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.abort()

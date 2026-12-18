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

from models import (
    Assignment,
    Exchange,
    GiftProgress,
    Participant,
    ParticipantStatus,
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
        self, exchange: Exchange, *, expected_version: int | None = None
    ) -> None:
        """Replace a stored exchange. Raises ``NotFoundError`` if the ID is
        unknown. Does not upsert.

        When ``expected_version`` is given, the update is a compare-and-
        swap: the stored ``version`` must equal it, otherwise
        ``VersionConflictError`` is raised and nothing is written. This is
        the optimistic-concurrency token for lifecycle mutations."""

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

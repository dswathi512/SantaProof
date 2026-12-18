"""SantaProof repository interfaces and in-memory implementations.

Phase 5A: storage abstraction only — no business workflows, no HTTP,
no AWS. In-memory implementations are isolated per instance for tests
and local development.
"""

from .errors import (
    ConsistencyError,
    DuplicateError,
    NotFoundError,
    RepositoryError,
    VersionConflictError,
)
from .interfaces import (
    AssignmentRepository,
    ExchangeRepository,
    GiftProgressRepository,
    ParticipantRepository,
    RestrictionRepository,
    UserRepository,
    WishlistRepository,
)
from .memory.assignments import InMemoryAssignmentRepository
from .memory.exchanges import InMemoryExchangeRepository
from .memory.gifts import InMemoryGiftProgressRepository
from .memory.participants import InMemoryParticipantRepository
from .memory.restrictions import InMemoryRestrictionRepository
from .memory.users import InMemoryUserRepository
from .memory.wishlists import InMemoryWishlistRepository

__all__ = [
    "AssignmentRepository",
    "ConsistencyError",
    "DuplicateError",
    "ExchangeRepository",
    "GiftProgressRepository",
    "InMemoryAssignmentRepository",
    "InMemoryExchangeRepository",
    "InMemoryGiftProgressRepository",
    "InMemoryParticipantRepository",
    "InMemoryRestrictionRepository",
    "InMemoryUserRepository",
    "InMemoryWishlistRepository",
    "NotFoundError",
    "ParticipantRepository",
    "RepositoryError",
    "RestrictionRepository",
    "UserRepository",
    "VersionConflictError",
    "WishlistRepository",
]

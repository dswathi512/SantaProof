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
    IdentityLinkRepository,
    NotificationRepository,
    ParticipantRepository,
    PendingRecoveryRepository,
    RestrictionRepository,
    UnitOfWork,
    UserRepository,
    WishlistRepository,
)
from .memory.assignments import InMemoryAssignmentRepository
from .memory.exchanges import InMemoryExchangeRepository
from .memory.gifts import InMemoryGiftProgressRepository
from .memory.identity_links import InMemoryIdentityLinkRepository
from .memory.notifications import InMemoryNotificationRepository
from .memory.participants import InMemoryParticipantRepository
from .memory.proposals import InMemoryPendingRecoveryRepository
from .memory.restrictions import InMemoryRestrictionRepository
from .memory.unit_of_work import InMemoryUnitOfWork
from .memory.users import InMemoryUserRepository
from .memory.wishlists import InMemoryWishlistRepository

__all__ = [
    "AssignmentRepository",
    "ConsistencyError",
    "DuplicateError",
    "ExchangeRepository",
    "GiftProgressRepository",
    "IdentityLinkRepository",
    "InMemoryAssignmentRepository",
    "InMemoryExchangeRepository",
    "InMemoryGiftProgressRepository",
    "InMemoryIdentityLinkRepository",
    "InMemoryNotificationRepository",
    "InMemoryParticipantRepository",
    "InMemoryPendingRecoveryRepository",
    "InMemoryRestrictionRepository",
    "InMemoryUnitOfWork",
    "InMemoryUserRepository",
    "InMemoryWishlistRepository",
    "NotFoundError",
    "NotificationRepository",
    "ParticipantRepository",
    "PendingRecoveryRepository",
    "RepositoryError",
    "RestrictionRepository",
    "UnitOfWork",
    "UserRepository",
    "VersionConflictError",
    "WishlistRepository",
]

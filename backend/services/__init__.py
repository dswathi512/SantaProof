"""SantaProof application services.

Business logic layer between HTTP handlers and repositories. Services
receive repository interfaces via constructor injection — no globals,
no storage or AWS details.
"""

from .assignment_service import AssignmentService, MyAssignment
from .errors import (
    ConcurrentModificationError,
    DrawAlreadyExistsError,
    DuplicateParticipationError,
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InfeasibleDrawError,
    InvalidLifecycleTransitionError,
    InvalidOrganizerModeError,
    InvalidParticipantTransitionError,
    InvalidRestrictionError,
    InvalidWishlistError,
    OrphanedGenerationError,
    ParticipantNotFoundError,
    ServiceError,
    UnauthorizedError,
    UserNotFoundError,
    WishlistNotFoundError,
)
from .exchange_service import ExchangeService
from .participant_service import ParticipantService
from .wishlist_service import WishlistService

__all__ = [
    "AssignmentService",
    "ConcurrentModificationError",
    "DrawAlreadyExistsError",
    "DuplicateParticipationError",
    "ExchangeNotAcceptingParticipantsError",
    "ExchangeNotFoundError",
    "ExchangeService",
    "InfeasibleDrawError",
    "InvalidLifecycleTransitionError",
    "InvalidOrganizerModeError",
    "InvalidParticipantTransitionError",
    "InvalidRestrictionError",
    "InvalidWishlistError",
    "MyAssignment",
    "OrphanedGenerationError",
    "ParticipantNotFoundError",
    "ParticipantService",
    "ServiceError",
    "UnauthorizedError",
    "UserNotFoundError",
    "WishlistNotFoundError",
    "WishlistService",
]

"""SantaProof application services.

Business logic layer between HTTP handlers and repositories. Services
receive repository interfaces via constructor injection — no globals,
no storage or AWS details.
"""

from .errors import (
    DuplicateParticipationError,
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    InvalidLifecycleTransitionError,
    InvalidOrganizerModeError,
    InvalidParticipantTransitionError,
    InvalidRestrictionError,
    InvalidWishlistError,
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
    "DuplicateParticipationError",
    "ExchangeNotAcceptingParticipantsError",
    "ExchangeNotFoundError",
    "ExchangeService",
    "InvalidLifecycleTransitionError",
    "InvalidOrganizerModeError",
    "InvalidParticipantTransitionError",
    "InvalidRestrictionError",
    "InvalidWishlistError",
    "ParticipantNotFoundError",
    "ParticipantService",
    "ServiceError",
    "UnauthorizedError",
    "UserNotFoundError",
    "WishlistNotFoundError",
    "WishlistService",
]

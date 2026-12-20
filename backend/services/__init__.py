"""SantaProof application services.

Business logic layer between HTTP handlers and repositories. Services
receive repository interfaces via constructor injection — no globals,
no storage or AWS details.
"""

from .assignment_service import AssignmentService, MyAssignment
from .errors import (
    AssignmentsUnavailableError,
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
    NoActiveGenerationError,
    NoPendingRecoveryError,
    OrphanedGenerationError,
    ParticipantNotFoundError,
    RecoveryComputationError,
    RecoveryPendingError,
    RestrictionNotFoundError,
    ServiceError,
    StaleProposalError,
    UnauthorizedError,
    UserNotFoundError,
    WishlistNotFoundError,
)
from .exchange_service import ExchangeService
from .gift_service import GiftService
from .notification_service import NotificationService
from .participant_service import ParticipantService
from .recovery_service import RecoveryService
from .user_service import UserService
from .wishlist_service import WishlistService

__all__ = [
    "AssignmentService",
    "AssignmentsUnavailableError",
    "ConcurrentModificationError",
    "DrawAlreadyExistsError",
    "DuplicateParticipationError",
    "ExchangeNotAcceptingParticipantsError",
    "ExchangeNotFoundError",
    "ExchangeService",
    "GiftService",
    "InfeasibleDrawError",
    "InvalidLifecycleTransitionError",
    "InvalidOrganizerModeError",
    "InvalidParticipantTransitionError",
    "InvalidRestrictionError",
    "InvalidWishlistError",
    "MyAssignment",
    "NoActiveGenerationError",
    "NotificationService",
    "NoPendingRecoveryError",
    "OrphanedGenerationError",
    "ParticipantNotFoundError",
    "ParticipantService",
    "RecoveryComputationError",
    "RecoveryPendingError",
    "RestrictionNotFoundError",
    "RecoveryService",
    "ServiceError",
    "StaleProposalError",
    "UnauthorizedError",
    "UserNotFoundError",
    "UserService",
    "WishlistNotFoundError",
    "WishlistService",
]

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
    ServiceError,
    StaleProposalError,
    UnauthorizedError,
    UserNotFoundError,
    WishlistNotFoundError,
)
from .exchange_service import ExchangeService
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
    "InfeasibleDrawError",
    "InvalidLifecycleTransitionError",
    "InvalidOrganizerModeError",
    "InvalidParticipantTransitionError",
    "InvalidRestrictionError",
    "InvalidWishlistError",
    "MyAssignment",
    "NoActiveGenerationError",
    "NoPendingRecoveryError",
    "OrphanedGenerationError",
    "ParticipantNotFoundError",
    "ParticipantService",
    "RecoveryComputationError",
    "RecoveryPendingError",
    "RecoveryService",
    "ServiceError",
    "StaleProposalError",
    "UnauthorizedError",
    "UserNotFoundError",
    "UserService",
    "WishlistNotFoundError",
    "WishlistService",
]

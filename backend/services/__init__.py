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
    ParticipantNotFoundError,
    ServiceError,
    UnauthorizedError,
    UserNotFoundError,
)
from .exchange_service import ExchangeService
from .participant_service import ParticipantService

__all__ = [
    "DuplicateParticipationError",
    "ExchangeNotAcceptingParticipantsError",
    "ExchangeNotFoundError",
    "ExchangeService",
    "InvalidLifecycleTransitionError",
    "InvalidOrganizerModeError",
    "InvalidParticipantTransitionError",
    "InvalidRestrictionError",
    "ParticipantNotFoundError",
    "ParticipantService",
    "ServiceError",
    "UnauthorizedError",
    "UserNotFoundError",
]

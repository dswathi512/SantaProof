"""Application-level service errors.

Raised by services; never contain assignment mappings or other private
participant data.
"""


class ServiceError(Exception):
    """Base class for application service errors."""


class ExchangeNotFoundError(ServiceError):
    """The referenced exchange does not exist."""


class UserNotFoundError(ServiceError):
    """The referenced user does not exist."""


class ParticipantNotFoundError(ServiceError):
    """The referenced participant does not exist in the exchange."""


class UnauthorizedError(ServiceError):
    """The actor may not perform this operation on this resource."""


class DuplicateParticipationError(ServiceError):
    """The user already participates in this exchange."""


class ExchangeNotAcceptingParticipantsError(ServiceError):
    """The exchange lifecycle state does not allow joining."""


class InvalidLifecycleTransitionError(ServiceError):
    """The requested exchange status transition is not allowed."""


class InvalidRestrictionError(ServiceError):
    """The restriction references invalid participants or participants
    from different exchanges."""


class InvalidOrganizerModeError(ServiceError):
    """The organizer participation mode is missing or invalid."""


class InvalidParticipantTransitionError(ServiceError):
    """The requested participant status transition is not allowed by the
    participant lifecycle."""


class InvalidWishlistError(ServiceError):
    """The wishlist payload violates domain-model constraints. The message
    never includes wishlist contents."""


class WishlistNotFoundError(ServiceError):
    """The actor has no wishlist in this exchange."""

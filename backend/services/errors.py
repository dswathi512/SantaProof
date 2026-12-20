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


class RestrictionNotFoundError(ServiceError):
    """No matching restriction exists for the actor in this exchange."""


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


class InfeasibleDrawError(ServiceError):
    """The initial draw cannot produce a valid assignment (too few
    active participants, infeasible restrictions, or invalid engine
    output). No partial assignments are persisted."""


class DrawAlreadyExistsError(ServiceError):
    """The exchange already has an active assignment generation; redraws
    require an explicit future workflow."""


class OrphanedGenerationError(ServiceError):
    """Assignment generation(s) exist for the exchange but no
    ``active_generation`` pointer is set — a previous write was only
    partially committed. The draw is rejected rather than risking an
    overwrite; orphaned data is never auto-activated or deleted."""


class ConcurrentModificationError(ServiceError):
    """The exchange changed between read and write (stale
    ``version``); the operation was rejected to avoid clobbering newer
    state."""


class NoActiveGenerationError(ServiceError):
    """Recovery was requested but the exchange has no active assignment
    generation (no draw has been committed)."""


class RecoveryPendingError(ServiceError):
    """A recovery proposal is already awaiting organizer approval for
    this exchange; a second recovery cannot start until it resolves."""


class NoPendingRecoveryError(ServiceError):
    """No pending recovery proposal exists for this exchange."""


class StaleProposalError(ServiceError):
    """The pending proposal no longer matches current exchange state
    (version, active generation, roster, restrictions, or gift
    metadata). It was discarded; recalculation is required."""


class AssignmentsUnavailableError(ServiceError):
    """The active assignment generation no longer matches the current
    JOINED roster (e.g. a dropout is pending recovery). Assignment reads
    fail closed until a consistent generation is activated. The message
    never identifies participants or pairs."""


class RecoveryComputationError(ServiceError):
    """The recovery engine could not compute a plan from the supplied
    state (inconsistent roster, restrictions, or assignments). Internal
    engine details are chained, not exposed."""

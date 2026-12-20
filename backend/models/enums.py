"""Domain enumerations for SantaProof.

All enums are ``str`` subclasses so they serialize to their string value
directly in JSON payloads.
"""

from enum import StrEnum


class ExchangeStatus(StrEnum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ParticipantStatus(StrEnum):
    JOINED = "joined"
    DROPPED_OUT = "dropped_out"
    REMOVED = "removed"


class GiftStatus(StrEnum):
    NOT_STARTED = "not_started"
    PLANNING = "planning"
    PURCHASED = "purchased"
    WRAPPED_READY = "wrapped_ready"


class GiftTransferability(StrEnum):
    YES = "yes"
    SOMEWHAT = "somewhat"
    NO = "no"


class OrganizerParticipationMode(StrEnum):
    """Whether the exchange creator also joins as a participant.

    Creation-time choice only — its effect is persisted as the presence
    (ORGANIZER_AND_PARTICIPANT) or absence (ORGANIZER_ONLY) of a normal
    ``Participant`` record, so no field on ``Exchange`` is required.
    """

    ORGANIZER_ONLY = "organizer_only"
    ORGANIZER_AND_PARTICIPANT = "organizer_and_participant"


class RecoveryStatus(StrEnum):
    SUCCESS = "success"
    NO_VALID_PLAN = "no_valid_plan"
    REQUIRES_APPROVAL = "requires_approval"
    FAILED = "failed"


class PrivacyRisk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PurchaseDisruption(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RecoveryProposalStatus(StrEnum):
    """Lifecycle of a persisted recovery proposal.

    ``PENDING`` is the only non-terminal state; ``ACTIVATED``,
    ``REJECTED`` and ``STALE`` are retained as audit history.
    """

    PENDING = "pending"
    ACTIVATED = "activated"
    REJECTED = "rejected"
    STALE = "stale"


class NotificationKind(StrEnum):
    """In-app notification types.

    Notifications carry only generic, participant-safe text — never
    assignment mappings, recipient identities or recovery diagnostics.
    """

    ASSIGNMENT_UPDATED = "assignment_updated"
    DRAW_COMPLETE = "draw_complete"
    RECOVERY_PROPOSED = "recovery_proposed"
    ORGANIZER_REVIEW = "organizer_review"

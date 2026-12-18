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

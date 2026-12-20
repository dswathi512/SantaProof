"""SantaProof domain models and data contracts.

Pure Python — no boto3, no DynamoDB, no matching or recovery logic.
"""

from .assignment import Assignment
from .enums import (
    ExchangeStatus,
    GiftStatus,
    GiftTransferability,
    NotificationKind,
    OrganizerParticipationMode,
    ParticipantStatus,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryProposalStatus,
    RecoveryStatus,
)
from .exchange import Exchange
from .gift import GiftProgress
from .identity_link import IdentityLink
from .notification import Notification
from .participant import Participant
from .recovery import ParticipantRecoveryOutcome, RecoveryResult
from .recovery_proposal import RecoveryProposal, RecoveryProposalSummary
from .restriction import Restriction
from .user import User
from .validation import validate_unique_restrictions
from .wishlist import Wishlist, WishlistItem

__all__ = [
    "Assignment",
    "Exchange",
    "ExchangeStatus",
    "GiftProgress",
    "GiftStatus",
    "GiftTransferability",
    "IdentityLink",
    "Notification",
    "NotificationKind",
    "OrganizerParticipationMode",
    "Participant",
    "ParticipantRecoveryOutcome",
    "ParticipantStatus",
    "PrivacyRisk",
    "PurchaseDisruption",
    "RecoveryProposal",
    "RecoveryProposalStatus",
    "RecoveryProposalSummary",
    "RecoveryResult",
    "RecoveryStatus",
    "Restriction",
    "User",
    "Wishlist",
    "WishlistItem",
    "validate_unique_restrictions",
]

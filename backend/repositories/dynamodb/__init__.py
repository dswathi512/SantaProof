"""DynamoDB-backed repository adapters.

Each adapter implements the corresponding interface from
``repositories.interfaces`` against a boto3 ``Table`` resource. Items
are flat attribute maps produced by ``encode``/``decode`` — no
DynamoDB-specific structures leak into application services.

This checkpoint stores model fields as plaintext attributes. KMS
envelope encryption of assignment payloads and proposal plans is a
later Phase 6 checkpoint; these adapters are NOT production-secure.
"""

from .assignments import DynamoAssignmentRepository
from .exchanges import DynamoExchangeRepository
from .gifts import DynamoGiftProgressRepository
from .identity_links import DynamoIdentityLinkRepository
from .notifications import DynamoNotificationRepository
from .participants import DynamoParticipantRepository
from .proposals import DynamoPendingRecoveryRepository, proposal_id_for_attempt
from .restrictions import DynamoRestrictionRepository
from .tables import (
    DynamoTables,
    create_tables,
    table_names,
    tables_from_resource,
)
from .users import DynamoUserRepository
from .wishlists import DynamoWishlistRepository

__all__ = [
    "DynamoAssignmentRepository",
    "DynamoExchangeRepository",
    "DynamoGiftProgressRepository",
    "DynamoIdentityLinkRepository",
    "DynamoNotificationRepository",
    "DynamoParticipantRepository",
    "DynamoPendingRecoveryRepository",
    "DynamoRestrictionRepository",
    "DynamoTables",
    "DynamoUserRepository",
    "DynamoWishlistRepository",
    "create_tables",
    "proposal_id_for_attempt",
    "table_names",
    "tables_from_resource",
]

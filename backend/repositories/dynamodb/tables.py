"""Table names, key schemas and local table provisioning.

Key design (approved Phase 6A/6B):

- ``Users``:            HASH ``user_id``
- ``Exchanges``:        HASH ``exchange_id``; GSI ``OrganizerIdIndex``
                        HASH ``organizer_id``
- ``Participants``:     HASH ``exchange_id``, RANGE ``participant_id``
- ``Restrictions``:     HASH ``exchange_id``, RANGE ``pair_key``
                        (``giver_id#recipient_id``)
- ``Wishlists``:        HASH ``exchange_id``, RANGE ``participant_id``
- ``GiftProgress``:     HASH ``exchange_id``, RANGE ``giver_id``
- ``Assignments``:      HASH ``exchange_id``, RANGE ``sort_key``
                        (``gen#<zero-padded>`` — one item per
                        generation holding a ``records`` map)
- ``RecoveryProposals``: HASH ``exchange_id``, RANGE ``proposal_id``
                        (``r0001``...; ``STATE`` singleton item)
- ``IdentityLinks``:    HASH ``link_key``
                        (``SUB#{cognito_sub}`` / ``USER#{user_id}`` —
                        two directional records per link)
- ``Notifications``:     HASH ``user_id``, RANGE ``notification_id``
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

USERS = "Users"
EXCHANGES = "Exchanges"
PARTICIPANTS = "Participants"
RESTRICTIONS = "Restrictions"
WISHLISTS = "Wishlists"
GIFT_PROGRESS = "GiftProgress"
ASSIGNMENTS = "Assignments"
RECOVERY_PROPOSALS = "RecoveryProposals"
IDENTITY_LINKS = "IdentityLinks"
NOTIFICATIONS = "Notifications"

ORGANIZER_GSI = "OrganizerIdIndex"
ORGANIZER_GSI_KEY = "organizer_id"
USER_GSI = "UserIdIndex"
USER_GSI_KEY = "user_id"

ALL_TABLES = (
    USERS,
    EXCHANGES,
    PARTICIPANTS,
    RESTRICTIONS,
    WISHLISTS,
    GIFT_PROGRESS,
    ASSIGNMENTS,
    RECOVERY_PROPOSALS,
    IDENTITY_LINKS,
    NOTIFICATIONS,
)


def table_prefix() -> str:
    return os.environ.get("SANTAPROOF_TABLE_PREFIX", "SantaProof-")


def table_names(prefix: str | None = None) -> dict[str, str]:
    p = prefix if prefix is not None else table_prefix()
    return {name: f"{p}{name}" for name in ALL_TABLES}


def _key(key_name: str, key_type: str = "HASH") -> dict[str, str]:
    return {"AttributeName": key_name, "KeyType": key_type}


def _attr(key_name: str, attr_type: str = "S") -> dict[str, str]:
    return {"AttributeName": key_name, "AttributeType": attr_type}


def _table_def(name: str) -> dict[str, Any]:
    """CreateTable input for a local/test table."""
    defs: dict[str, dict[str, Any]] = {
        USERS: {
            "KeySchema": [_key("user_id")],
            "AttributeDefinitions": [_attr("user_id")],
        },
        EXCHANGES: {
            "KeySchema": [_key("exchange_id")],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr(ORGANIZER_GSI_KEY),
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": ORGANIZER_GSI,
                    "KeySchema": [_key(ORGANIZER_GSI_KEY)],
                    "Projection": {"ProjectionType": "ALL"},
                    "ProvisionedThroughput": {
                        "ReadCapacityUnits": 5,
                        "WriteCapacityUnits": 5,
                    },
                }
            ],
        },
        PARTICIPANTS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("participant_id", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("participant_id"),
                _attr(USER_GSI_KEY),
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": USER_GSI,
                    "KeySchema": [_key(USER_GSI_KEY)],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        },
        RESTRICTIONS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("pair_key", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("pair_key"),
            ],
        },
        WISHLISTS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("participant_id", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("participant_id"),
            ],
        },
        GIFT_PROGRESS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("giver_id", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("giver_id"),
            ],
        },
        ASSIGNMENTS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("sort_key", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("sort_key"),
            ],
        },
        RECOVERY_PROPOSALS: {
            "KeySchema": [
                _key("exchange_id"),
                _key("proposal_id", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("exchange_id"),
                _attr("proposal_id"),
            ],
        },
        IDENTITY_LINKS: {
            "KeySchema": [_key("link_key")],
            "AttributeDefinitions": [_attr("link_key")],
        },
        NOTIFICATIONS: {
            "KeySchema": [
                _key("user_id"),
                _key("notification_id", "RANGE"),
            ],
            "AttributeDefinitions": [
                _attr("user_id"),
                _attr("notification_id"),
            ],
        },
    }
    spec = defs[name]
    spec["TableName"] = name
    spec["BillingMode"] = "PAY_PER_REQUEST"
    return spec


def create_tables(
    client: Any, prefix: str | None = None
) -> dict[str, str]:
    """Create all SantaProof tables (idempotent-ish: ignores
    ResourceInUseException). Returns the resolved table names.
    Intended for local development and Moto tests — production
    tables are provisioned by SAM."""
    names = table_names(prefix)
    for logical, physical in names.items():
        spec = _table_def(logical)
        spec["TableName"] = physical
        try:
            client.create_table(**spec)
        except client.exceptions.ResourceInUseException:
            pass
    return names


@dataclass(frozen=True)
class DynamoTables:
    """Resolved boto3 Table resources for all repositories."""

    users: Any
    exchanges: Any
    participants: Any
    restrictions: Any
    wishlists: Any
    gift_progress: Any
    assignments: Any
    recovery_proposals: Any
    identity_links: Any
    notifications: Any


def tables_from_resource(
    resource: Any, prefix: str | None = None
) -> DynamoTables:
    """Build Table handles from a boto3 DynamoDB resource."""
    names = table_names(prefix)
    return DynamoTables(
        users=resource.Table(names[USERS]),
        exchanges=resource.Table(names[EXCHANGES]),
        participants=resource.Table(names[PARTICIPANTS]),
        restrictions=resource.Table(names[RESTRICTIONS]),
        wishlists=resource.Table(names[WISHLISTS]),
        gift_progress=resource.Table(names[GIFT_PROGRESS]),
        assignments=resource.Table(names[ASSIGNMENTS]),
        recovery_proposals=resource.Table(names[RECOVERY_PROPOSALS]),
        identity_links=resource.Table(names[IDENTITY_LINKS]),
        notifications=resource.Table(names[NOTIFICATIONS]),
    )

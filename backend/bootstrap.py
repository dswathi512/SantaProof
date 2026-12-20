"""Composition root — wires repositories, auth and services for the
Lambda handler.

``build_local_handler`` uses in-memory repositories (tests, local
development — no AWS needed). ``build_handler`` wires the DynamoDB
adapters, KMS envelope cipher, identity resolver and the API Gateway
claims authenticator for deployment.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from auth import IdentityResolver, LambdaRequestAuthenticator
from handlers.api import ServiceRegistry, create_handler
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryIdentityLinkRepository,
    InMemoryNotificationRepository,
    InMemoryParticipantRepository,
    InMemoryPendingRecoveryRepository,
    InMemoryRestrictionRepository,
    InMemoryUnitOfWork,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
)
from repositories.dynamodb import (
    DynamoAssignmentRepository,
    DynamoExchangeRepository,
    DynamoGiftProgressRepository,
    DynamoIdentityLinkRepository,
    DynamoNotificationRepository,
    DynamoParticipantRepository,
    DynamoPendingRecoveryRepository,
    DynamoRestrictionRepository,
    DynamoUserRepository,
    DynamoWishlistRepository,
    tables_from_resource,
)
from repositories.dynamodb.unit_of_work import DynamoUnitOfWork
from security import EnvelopeCipher
from services import (
    AssignmentService,
    ExchangeService,
    GiftService,
    NotificationService,
    ParticipantService,
    RecoveryService,
    UserService,
    WishlistService,
)
from services._email import SesEmailSender


def _service_registry(
    repos: dict[str, Any],
    unit_of_work: Any = None,
    email_sender: Any = None,
) -> ServiceRegistry:
    # Email is opt-in via SANTAPROOF_EMAIL_FROM; when unset, in-app
    # notifications are the only channel.
    if email_sender is None:
        email_sender = SesEmailSender.from_env()
    assignments = AssignmentService(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        unit_of_work=unit_of_work,
        assignments=repos["assignments"],
        wishlists=repos["wishlists"],
        proposals=repos.get("proposals"),
        notifications=repos.get("notifications"),
        users=repos["users"],
        email_sender=email_sender,
    )
    return ServiceRegistry(
        users=UserService(
            users=repos["users"], identity_links=repos["identity_links"]
        ),
        exchanges=ExchangeService(
            users=repos["users"],
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            unit_of_work=unit_of_work,
        ),
        participants=ParticipantService(
            users=repos["users"],
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            restrictions=repos["restrictions"],
            unit_of_work=unit_of_work,
        ),
        wishlists=WishlistService(
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            wishlists=repos["wishlists"],
        ),
        assignments=assignments,
        gifts=GiftService(
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            assignments=assignments,
            gifts=repos["gifts"],
            unit_of_work=unit_of_work,
        ),
        recovery=RecoveryService(
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            restrictions=repos["restrictions"],
            assignments=repos["assignments"],
            wishlists=repos["wishlists"],
            gifts=repos["gifts"],
            proposals=repos["proposals"],
            unit_of_work=unit_of_work,
            notifications=repos.get("notifications"),
            users=repos["users"],
            email_sender=email_sender,
        ),
        notifications=NotificationService(
            notifications=repos["notifications"]
        ),
    )


CORS_ORIGINS_ENV = "CORS_ALLOWED_ORIGINS"


def _cors_origins(
    env: dict[str, str], explicit: tuple[str, ...]
) -> tuple[str, ...]:
    """Explicit ``cors_origins`` win; otherwise parse the comma-separated
    ``CORS_ALLOWED_ORIGINS`` env var. No wildcard is ever implied —
    an unset/empty value means no CORS headers are emitted."""
    if explicit:
        return tuple(explicit)
    raw = env.get(CORS_ORIGINS_ENV, "")
    return tuple(o.strip() for o in raw.split(",") if o.strip())


def _authenticator(
    resolver: IdentityResolver, env: dict[str, str]
) -> LambdaRequestAuthenticator:
    issuer = env.get("COGNITO_ISSUER")
    client_id = env.get("COGNITO_CLIENT_ID")
    if not issuer or not client_id:
        raise ValueError("COGNITO_ISSUER and COGNITO_CLIENT_ID must be set")
    return LambdaRequestAuthenticator(
        resolver, expected_issuer=issuer, expected_client_id=client_id
    )


def build_local_handler(
    *,
    cors_origins: tuple[str, ...] = (),
    environ: dict[str, str] | None = None,
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """In-memory handler for tests and local development.

    Still performs full claim validation — ``COGNITO_ISSUER`` and
    ``COGNITO_CLIENT_ID`` must be set (env or ``environ``) even
    though there is no real Cognito locally.
    """
    env = environ if environ is not None else os.environ
    participants = InMemoryParticipantRepository()
    users = InMemoryUserRepository()
    repos = {
        "users": users,
        "identity_links": InMemoryIdentityLinkRepository(users),
        "exchanges": InMemoryExchangeRepository(),
        "participants": participants,
        "restrictions": InMemoryRestrictionRepository(),
        "wishlists": InMemoryWishlistRepository(participants),
        "assignments": InMemoryAssignmentRepository(),
        "gifts": InMemoryGiftProgressRepository(),
        "proposals": InMemoryPendingRecoveryRepository(),
        "notifications": InMemoryNotificationRepository(),
    }
    uow = InMemoryUnitOfWork(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        wishlists=repos["wishlists"],
        assignments=repos["assignments"],
        gifts=repos["gifts"],
        proposals=repos["proposals"],
    )
    resolver = IdentityResolver(
        users=users, identity_links=repos["identity_links"]
    )
    authenticator = _authenticator(resolver, env)
    return create_handler(
        _service_registry(repos, uow),
        authenticator,
        cors_origins=_cors_origins(env, cors_origins),
    )


def build_handler(
    *,
    resource: Any = None,
    kms_client: Any = None,
    prefix: str | None = None,
    cors_origins: tuple[str, ...] = (),
    environ: dict[str, str] | None = None,
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Production wiring: DynamoDB repositories + KMS cipher +
    Cognito-claims authenticator.

    Environment variables:
    - ``COGNITO_ISSUER`` / ``COGNITO_CLIENT_ID`` — expected claim values
      (``from_environment`` on the authenticator).
    - ``KMS_KEY_ID`` — KMS key for the envelope cipher.
    - ``SANTAPROOF_TABLE_PREFIX`` — optional table prefix.
    """
    import boto3  # deferred: keeps boto3 out of the import path for
    # pure in-memory use

    env = environ if environ is not None else os.environ
    missing = [
        name
        for name in ("KMS_KEY_ID", "COGNITO_ISSUER", "COGNITO_CLIENT_ID")
        if not env.get(name)
    ]
    if missing:
        raise ValueError(
            "missing required configuration: " + ", ".join(missing)
        )
    if resource is None:
        resource = boto3.resource("dynamodb")
    if kms_client is None:
        kms_client = boto3.client("kms")

    tables = tables_from_resource(resource, prefix=prefix)
    cipher = EnvelopeCipher(kms_client, key_id=env["KMS_KEY_ID"])

    dynamo_participants = DynamoParticipantRepository(tables.participants)
    repos = {
        "users": DynamoUserRepository(tables.users),
        "identity_links": DynamoIdentityLinkRepository(
            tables.identity_links, tables.users
        ),
        "exchanges": DynamoExchangeRepository(tables.exchanges),
        "participants": dynamo_participants,
        "restrictions": DynamoRestrictionRepository(tables.restrictions),
        "wishlists": DynamoWishlistRepository(
            tables.wishlists, dynamo_participants
        ),
        "assignments": DynamoAssignmentRepository(tables.assignments, cipher),
        "gifts": DynamoGiftProgressRepository(tables.gift_progress),
        "proposals": DynamoPendingRecoveryRepository(
            tables.recovery_proposals, cipher
        ),
        "notifications": DynamoNotificationRepository(tables.notifications),
    }
    uow = DynamoUnitOfWork(tables=tables, cipher=cipher)
    resolver = IdentityResolver(
        users=repos["users"], identity_links=repos["identity_links"]
    )
    authenticator = _authenticator(resolver, env)
    return create_handler(
        _service_registry(repos, uow),
        authenticator,
        cors_origins=_cors_origins(env, cors_origins),
    )

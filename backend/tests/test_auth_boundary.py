"""Phase 6D.2 — API Gateway v2 authentication boundary."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from auth import (
    ActorContext,
    IdentityResolver,
    LambdaRequestAuthenticator,
    UnauthenticatedError,
    UnknownIdentityError,
)
from models import IdentityLink, User
from repositories import (
    InMemoryIdentityLinkRepository,
    InMemoryUserRepository,
)

NOW = datetime(2025, 12, 1, tzinfo=UTC)
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_abc123"
CLIENT_ID = "santaproof-web-client"
SUB = "f0e1d2c3-0000-4000-8000-000000000001"


@pytest.fixture
def resolver():
    users = InMemoryUserRepository()
    users.add(User("usr-1", "user@example.com", "User", NOW))
    links = InMemoryIdentityLinkRepository(users)
    links.add(IdentityLink(subject=SUB, user_id="usr-1"))
    return IdentityResolver(users=users, identity_links=links)


@pytest.fixture
def authenticator(resolver):
    return LambdaRequestAuthenticator(
        resolver, expected_issuer=ISSUER, expected_client_id=CLIENT_ID
    )


def _event(claims=None, **overrides):
    """Build a minimal API Gateway HTTP API v2 proxy event."""
    if claims is None:
        claims = {
            "sub": SUB,
            "iss": ISSUER,
            "token_use": "access",
            "client_id": CLIENT_ID,
            "exp": "1893456000",
        }
    event = {
        "version": "2.0",
        "routeKey": "ANY /api/{proxy+}",
        "rawPath": "/api/exchanges",
        "requestContext": {
            "accountId": "123456789012",
            "authorizer": {"jwt": {"claims": claims}},
        },
    }
    for key, value in overrides.items():
        event[key] = value
    return event


# -- happy path ---------------------------------------------------------


def test_verified_access_token_claims_resolve_to_actor(authenticator):
    actor = authenticator.authenticate(_event())
    assert isinstance(actor, ActorContext)
    assert actor.actor_user_id == "usr-1"


def test_frontend_supplied_ids_are_ignored(authenticator):
    """Body/query/path/headers naming a different user must have no
    effect — only authorizer claims establish the actor."""
    event = _event()
    event["body"] = '{"user_id": "attacker", "actor_user_id": "attacker"}'
    event["queryStringParameters"] = {"user_id": "attacker"}
    event["pathParameters"] = {"user_id": "attacker"}
    event["headers"] = {"x-user-id": "attacker"}

    actor = authenticator.authenticate(event)
    assert actor.actor_user_id == "usr-1"


# -- claim validation -----------------------------------------------------


def test_missing_authorizer_context_rejected(authenticator):
    event = _event()
    del event["requestContext"]["authorizer"]
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(event)


def test_missing_jwt_claims_rejected(authenticator):
    event = _event()
    del event["requestContext"]["authorizer"]["jwt"]["claims"]
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(event)


def test_missing_sub_rejected(authenticator):
    claims = {
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_empty_sub_rejected(authenticator):
    claims = {
        "sub": "  ",
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_id_token_rejected(authenticator):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "id",
        "aud": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_missing_token_use_rejected(authenticator):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "client_id": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_unexpected_issuer_rejected(authenticator):
    claims = {
        "sub": SUB,
        "iss": "https://evil.example.com",
        "token_use": "access",
        "client_id": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_unexpected_client_rejected(authenticator):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": "some-other-client",
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_unknown_subject_fails_closed(authenticator):
    claims = {
        "sub": "unlinked-sub",
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
    }
    with pytest.raises(UnknownIdentityError):
        authenticator.authenticate(_event(claims=claims))


# -- construction ----------------------------------------------------------


def test_requires_configuration(resolver):
    with pytest.raises(ValueError):
        LambdaRequestAuthenticator(
            resolver, expected_issuer="", expected_client_id=CLIENT_ID
        )


def test_from_environment(monkeypatch, resolver):
    monkeypatch.setenv("COGNITO_ISSUER", ISSUER)
    monkeypatch.setenv("COGNITO_CLIENT_ID", CLIENT_ID)
    auth = LambdaRequestAuthenticator.from_environment(resolver)
    assert auth.authenticate(_event()).actor_user_id == "usr-1"


def test_from_environment_missing_vars(resolver, monkeypatch):
    monkeypatch.delenv("COGNITO_ISSUER", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    with pytest.raises(ValueError):
        LambdaRequestAuthenticator.from_environment(resolver)


def test_aud_fallback_accepted_for_client(authenticator):
    """Claim sets exposing only ``aud`` (id-token shape) still resolve
    client identity — but token_use must still be access."""
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
        "aud": CLIENT_ID,
    }
    assert authenticator.authenticate(_event(claims=claims)).actor_user_id == "usr-1"


# -- client_id / aud precedence regressions ---------------------------------


def test_empty_client_id_cannot_be_bypassed_by_aud(authenticator):
    """A present-but-empty client_id must NOT fall back to aud."""
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": "",
        "aud": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_mismatched_client_id_cannot_be_bypassed_by_aud(authenticator):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": "attacker-client",
        "aud": CLIENT_ID,
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))


def test_correct_client_id_accepted_regardless_of_aud(authenticator):
    """For access tokens client_id is authoritative; a stray aud
    claim does not override it."""
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
        "aud": "unrelated-audience",
    }
    assert authenticator.authenticate(_event(claims=claims)).actor_user_id == "usr-1"


def test_missing_client_id_and_aud_rejected(authenticator):
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "access",
    }
    with pytest.raises(UnauthenticatedError):
        authenticator.authenticate(_event(claims=claims))

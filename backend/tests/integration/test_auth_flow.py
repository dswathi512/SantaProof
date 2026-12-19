"""Phase 6D.3 — end-to-end authentication flow integration tests.

Exercises the narrowest REAL path that exists today (no HTTP router
is implemented yet):

    API Gateway v2 event
    -> LambdaRequestAuthenticator (claims extraction + validation)
    -> IdentityResolver (sub -> internal user_id)
    -> ActorContext
    -> application service invoked with actor_user_id

All repositories and services are the real in-memory implementations;
only Cognito/API Gateway itself is represented by a claims dict,
which is exactly what the deployed JWT authorizer will inject.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

import pytest

from auth import (
    ActorContext,
    AuthenticatedIdentity,
    AuthenticationError,
    IdentityResolver,
    LambdaRequestAuthenticator,
    TokenUse,
    UnauthenticatedError,
    UnknownIdentityError,
)
from models import ExchangeStatus, OrganizerParticipationMode
from repositories import InMemoryIdentityLinkRepository
from services import UnauthorizedError, UserService

from .helpers import build_env, create_exchange

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
FUTURE = date(2026, 12, 25)
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_test"
CLIENT_ID = "santaproof-web-client"

ORG_SUB = "sub-org-0001"
ALICE_SUB = "sub-alice-0002"
STRANGER_SUB = "sub-stranger-0003"


class _Spy:
    """Wraps a service and records every ``actor_user_id`` kwarg."""

    def __init__(self, service):
        self._service = service
        self.calls: list[str] = []

    def __getattr__(self, name):
        attr = getattr(self._service, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            if "actor_user_id" in kwargs:
                self.calls.append(kwargs["actor_user_id"])
            return attr(*args, **kwargs)

        return wrapper


@pytest.fixture
def auth_env():
    """Real services + repositories + full auth stack (in-memory)."""
    env = build_env(users=())
    links = InMemoryIdentityLinkRepository(env["users"])
    resolver = IdentityResolver(users=env["users"], identity_links=links)
    authenticator = LambdaRequestAuthenticator(
        resolver, expected_issuer=ISSUER, expected_client_id=CLIENT_ID
    )
    provisioning = UserService(users=env["users"], identity_links=links)
    return {
        **env,
        "links": links,
        "resolver": resolver,
        "authenticator": authenticator,
        "provisioning": provisioning,
    }


def _identity(sub: str, token_use: TokenUse = TokenUse.ACCESS):
    return AuthenticatedIdentity(
        subject=sub, issuer=ISSUER, token_use=token_use
    )


def _event(sub: str, **claim_overrides):
    claims = {
        "sub": sub,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
        "exp": "1893456000",
    }
    claims.update(claim_overrides)
    return {
        "version": "2.0",
        "routeKey": "ANY /api/{proxy+}",
        "requestContext": {"authorizer": {"jwt": {"claims": claims}}},
    }


def _actor(auth_env, sub: str) -> ActorContext:
    return auth_env["authenticator"].authenticate(_event(sub))


def _provision_pair(auth_env):
    org = auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="org@example.com", display_name="Org"
    )
    alice = auth_env["provisioning"].provision(
        _identity(ALICE_SUB), email="alice@example.com", display_name="Alice"
    )
    return org, alice


# === Full request path ==================================================


def test_full_path_event_to_service_actor(auth_env):
    """Provision org + alice, create/open exchange, join — every actor
    decision flows through authenticated events."""
    org, alice = _provision_pair(auth_env)

    # Organizer creates the exchange using ONLY the resolved actor id.
    ex = auth_env["exchange_service"].create_exchange(
        organizer_id=org.actor_user_id,
        name="Xmas",
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
    )
    assert ex.organizer_id == org.actor_user_id != ORG_SUB

    # Organizer authenticates via event and opens the exchange.
    org_actor = _actor(auth_env, ORG_SUB)
    opened = auth_env["exchange_service"].transition_status(
        ex.exchange_id,
        actor_user_id=org_actor.actor_user_id,
        target=ExchangeStatus.OPEN,
    )
    assert opened.status is ExchangeStatus.OPEN

    # Alice authenticates and joins — join_exchange takes the joining
    # user_id, which the HTTP layer will source from the actor context.
    alice_actor = _actor(auth_env, ALICE_SUB)
    auth_env["participant_service"].join_exchange(
        ex.exchange_id, user_id=alice_actor.actor_user_id
    )

    # Internal ids, never subs, reached the services.
    assert org.actor_user_id.startswith("usr-")
    assert alice.actor_user_id.startswith("usr-")
    assert ORG_SUB not in (org.actor_user_id, alice.actor_user_id)


def test_service_receives_internal_id_never_sub(auth_env):
    """A spy proves actor_user_id kwargs are internal ids, not subs."""
    auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="org@example.com", display_name="Org"
    )
    actor = _actor(auth_env, ORG_SUB)
    ex = auth_env["exchange_service"].create_exchange(
        organizer_id=actor.actor_user_id,
        name="X",
        budget_amount=10.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
    )

    spy = _Spy(auth_env["exchange_service"])
    spy.transition_status(
        ex.exchange_id,
        actor_user_id=actor.actor_user_id,
        target=ExchangeStatus.OPEN,
    )

    assert spy.calls == [actor.actor_user_id]
    assert actor.actor_user_id.startswith("usr-")
    assert actor.actor_user_id != ORG_SUB


# === Fail-closed authentication =========================================


def test_missing_authorizer_context_never_reaches_service(auth_env):
    spy = _Spy(auth_env["exchange_service"])
    with pytest.raises(UnauthenticatedError):
        auth_env["authenticator"].authenticate({"requestContext": {}})
    assert spy.calls == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c.update(sub=""),
        lambda c: c.update(token_use="id"),
        lambda c: c.pop("token_use"),
        lambda c: c.update(iss="https://evil.example.com"),
        lambda c: c.update(client_id="other-client"),
        lambda c: (c.update(client_id=""), c.update(aud=CLIENT_ID)),
        lambda c: (c.pop("client_id"), c.pop("aud", None)),
    ],
)
def test_invalid_claims_fail_before_service(auth_env, mutate):
    """Each malformed claim set is rejected before any service call."""
    claims = {
        "sub": ORG_SUB,
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
    }
    mutate(claims)
    event = {
        "requestContext": {
            "authorizer": {"jwt": {"claims": claims}}
        }
    }
    with pytest.raises(UnauthenticatedError):
        auth_env["authenticator"].authenticate(event)


def test_unlinked_subject_fails_closed_before_service(auth_env):
    """Authenticated but unknown sub -> AuthenticationError, service
    never invoked, and it is NOT an authorization failure."""
    spy = _Spy(auth_env["exchange_service"])
    with pytest.raises(UnknownIdentityError) as exc_info:
        auth_env["authenticator"].authenticate(_event(STRANGER_SUB))
    assert spy.calls == []
    assert isinstance(exc_info.value, AuthenticationError)
    assert not isinstance(exc_info.value, UnauthorizedError)


# === Actor spoofing ======================================================


def test_request_supplied_ids_cannot_override_actor(auth_env):
    org, alice = _provision_pair(auth_env)
    ex = create_exchange(auth_env, organizer=org.actor_user_id)

    # Mallory's verified claims say ALICE; every request-supplied
    # field claims to be the organizer.
    event = _event(ALICE_SUB)
    event["body"] = '{"actor_user_id": "usr-org", "user_id": "usr-org"}'
    event["queryStringParameters"] = {"actor_user_id": "usr-org"}
    event["pathParameters"] = {"user_id": "usr-org"}
    event["headers"] = {
        "x-actor-user-id": "usr-org",
        "x-user-id": "usr-org",
    }

    actor = auth_env["authenticator"].authenticate(event)
    assert actor.actor_user_id == alice.actor_user_id != "usr-org"

    # Organizer-only call with the resolved (alice) actor is denied —
    # the spoofed organizer id had no effect.
    with pytest.raises(UnauthorizedError):
        auth_env["exchange_service"].update_settings(
            ex.exchange_id,
            actor_user_id=actor.actor_user_id,
            name="hacked",
        )
    assert (
        auth_env["exchange_service"]
        .get_exchange(ex.exchange_id)
        .name
        == "Xmas"
    )


# === Provisioning through the auth stack =================================


def test_provisioning_creates_exactly_one_user_and_link(auth_env):
    actor = auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="org@example.com", display_name="Org"
    )
    assert auth_env["users"].exists(actor.actor_user_id)
    assert (
        auth_env["links"].get_by_subject(ORG_SUB).user_id
        == actor.actor_user_id
    )
    assert (
        auth_env["links"].get_for_user(actor.actor_user_id).subject
        == ORG_SUB
    )
    assert len(auth_env["users"]._users) == 1


def test_same_email_different_subjects_create_separate_users(auth_env):
    """Email equality never merges identities."""
    a = auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="shared@example.com", display_name="A"
    )
    b = auth_env["provisioning"].provision(
        _identity(ALICE_SUB), email="shared@example.com", display_name="B"
    )
    assert a.actor_user_id != b.actor_user_id
    assert len(auth_env["users"]._users) == 2


def test_provisioned_email_never_verified(auth_env):
    actor = auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="org@example.com", display_name="Org"
    )
    assert (
        auth_env["users"].get(actor.actor_user_id).email_verified
        is False
    )


# === Logging / error hygiene =============================================


def test_no_sensitive_claims_logged(auth_env, caplog):
    """Auth and provisioning must not log raw tokens or claims."""
    auth_env["provisioning"].provision(
        _identity(ORG_SUB), email="org@example.com", display_name="Org"
    )
    with caplog.at_level(logging.DEBUG):
        _actor(auth_env, ORG_SUB)
        with pytest.raises(UnknownIdentityError):
            _actor(auth_env, STRANGER_SUB)
        with pytest.raises(UnauthenticatedError):
            auth_env["authenticator"].authenticate(
                _event(ORG_SUB, token_use="id")
            )
    blob = "\n".join(
        f"{r.levelname} {r.getMessage()}" for r in caplog.records
    )
    for secret in (ORG_SUB, STRANGER_SUB, CLIENT_ID):
        assert secret not in blob


def test_error_messages_do_not_leak_identity_details(auth_env):
    """Authn error strings are static — they never echo the sub or
    disclose account/email existence."""
    cases = [
        (_event(STRANGER_SUB), UnknownIdentityError),
        (
            _event(ORG_SUB, iss="https://evil.example.com"),
            UnauthenticatedError,
        ),
    ]
    for event, exc_type in cases:
        with pytest.raises(exc_type) as exc_info:
            auth_env["authenticator"].authenticate(event)
        message = str(exc_info.value)
        assert STRANGER_SUB not in message
        assert ORG_SUB not in message
        assert "@" not in message

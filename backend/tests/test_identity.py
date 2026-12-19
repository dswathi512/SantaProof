"""Phase 6D.1 — authentication and identity-resolution contracts."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from auth import (
    ActorContext,
    AuthenticatedIdentity,
    AuthenticationError,
    IdentityResolver,
    TokenUse,
    UnknownIdentityError,
)
from models import IdentityLink, User
from repositories import (
    ConsistencyError,
    DuplicateError,
    InMemoryIdentityLinkRepository,
    InMemoryUserRepository,
    NotFoundError,
)

NOW = datetime(2025, 12, 1, tzinfo=UTC)
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_abc123"
SUB = "f0e1d2c3-0000-4000-8000-000000000001"


@pytest.fixture
def users() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
def links(users) -> InMemoryIdentityLinkRepository:
    return InMemoryIdentityLinkRepository(users)


@pytest.fixture
def resolver(users, links) -> IdentityResolver:
    return IdentityResolver(users=users, identity_links=links)


def _user(users: InMemoryUserRepository, uid: str = "usr-1", email: str | None = None):
    user = User(uid, email or f"{uid}@example.com", "Test User", NOW)
    users.add(user)
    return user


def _identity(sub: str = SUB, **kwargs) -> AuthenticatedIdentity:
    kwargs.setdefault("subject", sub)
    kwargs.setdefault("issuer", ISSUER)
    kwargs.setdefault("token_use", TokenUse.ACCESS)
    return AuthenticatedIdentity(**kwargs)


# -- AuthenticatedIdentity contract ------------------------------------


def test_identity_requires_subject_issuer_token_use():
    with pytest.raises(ValueError):
        _identity(subject="")
    with pytest.raises(ValueError):
        _identity(issuer="")
    with pytest.raises(ValueError):
        AuthenticatedIdentity(subject=SUB, issuer=ISSUER, token_use="bearer")


def test_identity_from_claims_reads_only_needed_fields():
    claims = {
        "sub": SUB,
        "iss": ISSUER,
        "token_use": "id",
        "aud": "client-123",
        "email": "user@example.com",  # deliberately ignored
        "scope": "aws.cognito.signin.user.admin",
    }
    identity = AuthenticatedIdentity.from_claims(claims)
    assert identity.subject == SUB
    assert identity.issuer == ISSUER
    assert identity.token_use is TokenUse.ID
    assert identity.client_id == "client-123"
    assert not hasattr(identity, "email")


def test_identity_from_claims_missing_sub_fails():
    with pytest.raises(ValueError):
        AuthenticatedIdentity.from_claims({"iss": ISSUER, "token_use": "access"})


# -- Resolution ---------------------------------------------------------


def test_linked_subject_resolves_to_internal_user(resolver, users, links):
    user = _user(users)
    links.add(IdentityLink(subject=SUB, user_id=user.user_id))

    actor = resolver.resolve(_identity())

    assert isinstance(actor, ActorContext)
    assert actor.actor_user_id == "usr-1"


def test_actor_context_carries_internal_id_not_subject(resolver, users, links):
    user = _user(users)
    links.add(IdentityLink(subject=SUB, user_id=user.user_id))

    actor = resolver.resolve(_identity())

    assert actor.actor_user_id == user.user_id != SUB
    assert not hasattr(actor, "subject")
    assert SUB not in repr(actor)


def test_unknown_subject_fails_closed_without_provisioning(
    resolver, users, links
):
    with pytest.raises(UnknownIdentityError):
        resolver.resolve(_identity(sub="unknown-sub"))
    # No user or link was created as a side effect.
    assert users.exists("usr-1") is False
    with pytest.raises(NotFoundError):
        links.get_by_subject("unknown-sub")


def test_repeated_resolution_is_idempotent(resolver, users, links):
    user = _user(users)
    links.add(IdentityLink(subject=SUB, user_id=user.user_id))

    first = resolver.resolve(_identity())
    second = resolver.resolve(_identity())
    third = resolver.resolve(_identity(token_use=TokenUse.ID))

    assert first == second == third
    assert first.actor_user_id == user.user_id


def test_email_equality_alone_does_not_link(resolver, users, links):
    # A user exists with the same email the external identity might
    # carry — but no IdentityLink. Resolution must still fail.
    _user(users, email="person@example.com")

    with pytest.raises(UnknownIdentityError):
        resolver.resolve(_identity())


def test_stale_link_to_missing_user_fails_closed(users, links, resolver):
    links.add(IdentityLink(subject=SUB, user_id="usr-gone"))

    with pytest.raises(UnknownIdentityError):
        resolver.resolve(_identity())


def test_resolver_rejects_non_identity_input(resolver):
    with pytest.raises(TypeError):
        resolver.resolve({"sub": SUB})  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        resolver.resolve("usr-1")  # type: ignore[arg-type]


# -- IdentityLink repository semantics ---------------------------------


def test_link_unique_by_subject_and_user(users, links):
    _user(users, "usr-1")
    _user(users, "usr-2")
    links.add(IdentityLink(subject=SUB, user_id="usr-1"))

    with pytest.raises(DuplicateError):
        links.add(IdentityLink(subject=SUB, user_id="usr-2"))
    with pytest.raises(ConsistencyError):
        links.add(IdentityLink(subject="other-sub", user_id="usr-1"))

    # Same subject -> same user is still a duplicate, not an update.
    with pytest.raises(DuplicateError):
        links.add(IdentityLink(subject=SUB, user_id="usr-1"))


def test_get_for_user_roundtrip(links):
    links.add(IdentityLink(subject=SUB, user_id="usr-1"))
    assert links.get_for_user("usr-1").subject == SUB
    with pytest.raises(NotFoundError):
        links.get_for_user("usr-2")


# -- Error taxonomy ------------------------------------------------------


def test_authentication_error_is_distinct_from_authorization():
    from services import UnauthorizedError

    assert issubclass(UnknownIdentityError, AuthenticationError)
    assert not issubclass(UnknownIdentityError, UnauthorizedError)
    assert not issubclass(UnauthorizedError, AuthenticationError)

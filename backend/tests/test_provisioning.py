"""Phase 6D.2 — explicit user provisioning service."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from auth import (
    ActorContext,
    AuthenticatedIdentity,
    AuthenticationError,
    TokenUse,
)
from models import IdentityLink, User
from repositories import (
    ConsistencyError,
    InMemoryIdentityLinkRepository,
    InMemoryUserRepository,
)
from services import ConcurrentModificationError, UserService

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
def service(users, links) -> UserService:
    return UserService(users=users, identity_links=links)


def _identity(token_use: TokenUse = TokenUse.ACCESS) -> AuthenticatedIdentity:
    return AuthenticatedIdentity(
        subject=SUB, issuer=ISSUER, token_use=token_use
    )


def test_provision_creates_user_link_and_actor(service, users, links):
    actor = service.provision(
        _identity(), email="new@example.com", display_name="New User"
    )

    assert isinstance(actor, ActorContext)
    user = users.get(actor.actor_user_id)
    assert user.email == "new@example.com"
    assert user.user_id.startswith("usr-")
    assert links.get_by_subject(SUB).user_id == user.user_id
    assert links.get_for_user(user.user_id).subject == SUB


def test_repeated_provisioning_is_idempotent(service, users, links):
    first = service.provision(
        _identity(), email="a@example.com", display_name="A"
    )
    second = service.provision(
        _identity(), email="different@example.com", display_name="B"
    )

    assert first == second
    # Exactly one user was created — profile args are ignored on retry.
    assert users.get(first.actor_user_id).email == "a@example.com"


def test_provision_rejects_non_access_token(service):
    with pytest.raises(AuthenticationError):
        service.provision(
            _identity(token_use=TokenUse.ID),
            email="a@example.com",
            display_name="A",
        )


def test_provision_rejects_non_identity_input(service):
    with pytest.raises(TypeError):
        service.provision(
            {"sub": SUB},  # type: ignore[arg-type]
            email="a@example.com",
            display_name="A",
        )


def test_provision_lost_race_resolves_winner(service, users, links, monkeypatch):
    """If the atomic write fails but the subject is now linked (a
    concurrent provision won), the caller still gets an actor."""
    winner_user = User("usr-winner", "w@example.com", "Winner", NOW)
    winner_link = IdentityLink(subject=SUB, user_id="usr-winner")

    original = links.provision
    calls = {"n": 0}

    def flaky_provision(user, link):
        calls["n"] += 1
        if calls["n"] == 1:
            # Simulate losing the race: winner's records appear, then
            # our write conflicts.
            links._users.add(winner_user)
            links._by_subject[SUB] = winner_link
            links._by_user["usr-winner"] = SUB
            raise ConsistencyError("conflict")
        return original(user, link)

    monkeypatch.setattr(links, "provision", flaky_provision)

    actor = service.provision(
        _identity(), email="loser@example.com", display_name="Loser"
    )
    assert actor.actor_user_id == "usr-winner"


def test_provision_genuine_conflict_raises(service, links, monkeypatch):
    def always_fail(user, link):
        raise ConsistencyError("conflict")

    monkeypatch.setattr(links, "provision", always_fail)
    with pytest.raises(ConcurrentModificationError):
        service.provision(
            _identity(), email="a@example.com", display_name="A"
        )


def test_no_orphaned_user_when_provision_fails(service, users, links, monkeypatch):
    """A failed atomic provision must not leave a User behind — the
    repository writes user+link in one transaction."""
    def always_fail(user, link):
        raise ConsistencyError("conflict")

    monkeypatch.setattr(links, "provision", always_fail)
    with pytest.raises(ConcurrentModificationError):
        service.provision(
            _identity(), email="a@example.com", display_name="A"
        )
    # The in-memory provision validates conflicts before writing, so
    # a raised ConsistencyError means no User record was stored.
    assert users._users == {}


def test_provisioned_email_is_unverified(service, users):
    """Caller-supplied email must never appear verified — only a
    trusted verification flow may set email_verified later."""
    actor = service.provision(
        _identity(), email="person@example.com", display_name="Person"
    )
    assert users.get(actor.actor_user_id).email_verified is False

"""Phase 6D.2 — DynamoDB IdentityLink adapter (Moto)."""

from __future__ import annotations

from datetime import UTC, datetime

import boto3
import pytest
from moto import mock_aws

from models import IdentityLink, User
from repositories import (
    ConsistencyError,
    DuplicateError,
    NotFoundError,
)
from repositories.dynamodb import (
    DynamoIdentityLinkRepository,
    DynamoUserRepository,
    create_tables,
    tables_from_resource,
)

NOW = datetime(2025, 12, 1, tzinfo=UTC)
SUB = "f0e1d2c3-0000-4000-8000-000000000001"
SUB2 = "f0e1d2c3-0000-4000-8000-000000000002"


@pytest.fixture
def env():
    with mock_aws():
        client = boto3.client("dynamodb", region_name="us-east-1")
        create_tables(client)
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        tables = tables_from_resource(resource)
        yield {
            "users": DynamoUserRepository(tables.users),
            "links": DynamoIdentityLinkRepository(
                tables.identity_links, tables.users
            ),
            "tables": tables,
        }


def _user(uid: str = "usr-1") -> User:
    return User(uid, f"{uid}@example.com", "Test User", NOW)


def _link(subject: str = SUB, user_id: str = "usr-1") -> IdentityLink:
    return IdentityLink(subject=subject, user_id=user_id)


def test_add_and_get_both_directions(env):
    env["links"].add(_link())

    by_sub = env["links"].get_by_subject(SUB)
    by_user = env["links"].get_for_user("usr-1")

    assert by_sub == by_user == _link()


def test_get_missing_raises_not_found(env):
    with pytest.raises(NotFoundError):
        env["links"].get_by_subject("nope")
    with pytest.raises(NotFoundError):
        env["links"].get_for_user("nope")


def test_duplicate_subject_rejected(env):
    env["links"].add(_link())
    with pytest.raises(DuplicateError):
        env["links"].add(_link(user_id="usr-2"))


def test_user_relink_to_different_subject_rejected(env):
    env["links"].add(_link())
    with pytest.raises(ConsistencyError):
        env["links"].add(_link(subject=SUB2))


def test_provision_creates_user_and_both_link_items_atomically(env):
    user = _user()
    env["links"].provision(user, _link())

    # User is retrievable through the normal user repository.
    assert env["users"].get("usr-1") == user
    assert env["links"].get_by_subject(SUB).user_id == "usr-1"
    assert env["links"].get_for_user("usr-1").subject == SUB
    # Both directional items physically exist.
    table = env["tables"].identity_links
    assert table.get_item(Key={"link_key": f"SUB#{SUB}"}).get("Item")
    assert table.get_item(Key={"link_key": "USER#usr-1"}).get("Item")


def test_provision_is_idempotent_for_identical_pair(env):
    user = _user()
    env["links"].provision(user, _link())
    env["links"].provision(user, _link())  # retry — no error
    assert env["users"].exists("usr-1")


def test_provision_rejects_conflicting_subject(env):
    env["links"].provision(_user("usr-1"), _link())
    other = User("usr-2", "usr-2@example.com", "Other", NOW)
    with pytest.raises(ConsistencyError):
        env["links"].provision(other, _link(user_id="usr-2"))
    # The loser left nothing behind.
    assert not env["users"].exists("usr-2")
    assert env["links"].get_by_subject(SUB).user_id == "usr-1"


def test_provision_rejects_user_link_conflict(env):
    env["links"].provision(_user("usr-1"), _link(subject=SUB))
    # Same user_id linked from a different subject must not succeed.
    other = User("usr-1", "usr-1@example.com", "Test User", NOW)
    with pytest.raises(ConsistencyError):
        env["links"].provision(other, _link(subject=SUB2))


def test_provision_rejects_mismatched_link(env):
    with pytest.raises(ValueError):
        env["links"].provision(_user("usr-1"), _link(user_id="usr-2"))


def test_link_persists_no_email(env):
    """Identity links must not key on email — the stored items carry
    only subject/user_id link data."""
    env["links"].provision(_user(), _link())
    item = env["tables"].identity_links.get_item(
        Key={"link_key": f"SUB#{SUB}"}
    )["Item"]
    assert "email" not in item

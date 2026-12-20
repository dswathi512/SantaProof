"""Dev-only dummy participant seeding — marker safety and cleanup."""

from __future__ import annotations

import boto3
import pytest
from moto import mock_aws

from models import Exchange, ExchangeStatus, OrganizerParticipationMode
from repositories.dynamodb._serde import encode
from repositories.dynamodb.tables import create_tables
from scripts.seed_dummies import (
    DUMMY_PARTICIPANT_PREFIX,
    DUMMY_USER_PREFIX,
    cleanup_dummies,
    dummy_display_name,
    mark_dropped_out,
    seed_dummies,
)


@pytest.fixture
def ddb():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="ap-south-1")
        create_tables(resource.meta.client)
        yield resource


def _put_exchange(resource, status=ExchangeStatus.OPEN, **over):
    from datetime import UTC, date, datetime

    kwargs = dict(
        exchange_id="ex-seed",
        organizer_id="org-1",
        name="Seed Exchange",
        budget_amount=100.0,
        currency="USD",
        exchange_date=date(2026, 12, 25),
        status=status,
        version=1,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        active_generation=None,
        roster_version=0,
    )
    kwargs.update(over)
    item = Exchange(**kwargs).to_dict()
    resource.Table("SantaProof-Exchanges").put_item(Item=encode(item))


def test_seed_creates_marked_participants_and_wishlists(ddb):
    _put_exchange(ddb)
    created = seed_dummies(ddb, exchange_id="ex-seed", count=3,
                           with_wishlists=True)
    assert len(created) == 3
    assert all(c["participant_id"].startswith(DUMMY_PARTICIPANT_PREFIX)
               for c in created)

    parts = ddb.Table("SantaProof-Participants").scan()["Items"]
    assert len(parts) == 3
    assert all(p["user_id"].startswith(DUMMY_USER_PREFIX) for p in parts)
    assert all(p["participation_status"] == "joined" for p in parts)

    wishlists = ddb.Table("SantaProof-Wishlists").scan()["Items"]
    assert len(wishlists) == 3
    assert all(w["wishlist_id"].startswith("wl-dummy-") for w in wishlists)

    users = ddb.Table("SantaProof-Users").scan()["Items"]
    assert len(users) == 3
    assert all(u["email_verified"] is False for u in users)
    assert all("@santaproof.test" in u["email"] for u in users)


def test_seed_without_wishlists(ddb):
    _put_exchange(ddb)
    seed_dummies(ddb, exchange_id="ex-seed", count=2)
    assert ddb.Table("SantaProof-Wishlists").scan()["Items"] == []


def test_seed_refuses_non_open_exchange(ddb):
    _put_exchange(ddb, status=ExchangeStatus.CLOSED)
    with pytest.raises(SystemExit):
        seed_dummies(ddb, exchange_id="ex-seed", count=1)
    assert ddb.Table("SantaProof-Participants").scan()["Items"] == []


def test_cleanup_removes_only_dummies(ddb):
    _put_exchange(ddb)
    # A REAL participant that must survive cleanup.
    real_pid = "prt-real1"
    ddb.Table("SantaProof-Participants").put_item(Item={
        "exchange_id": "ex-seed", "participant_id": real_pid,
        "user_id": "user-real", "participation_status": "joined",
        "joined_at": "2026-12-01T00:00:00+00:00",
    })
    ddb.Table("SantaProof-Users").put_item(Item={
        "user_id": "user-real", "email": "real@example.com",
        "display_name": "Real Person", "created_at": "2026-12-01T00:00:00+00:00",
        "email_verified": True,
    })

    seed_dummies(ddb, exchange_id="ex-seed", count=2, with_wishlists=True)
    counts = cleanup_dummies(ddb, exchange_id="ex-seed")

    assert counts["participants"] == 2
    assert counts["users"] == 2

    remaining = ddb.Table("SantaProof-Participants").scan()["Items"]
    assert [p["participant_id"] for p in remaining] == [real_pid]
    assert ddb.Table("SantaProof-Wishlists").scan()["Items"] == []
    users = {u["user_id"] for u in ddb.Table("SantaProof-Users").scan()["Items"]}
    assert users == {"user-real"}


def test_cleanup_removes_restrictions_touching_dummies(ddb):
    _put_exchange(ddb)
    seed_dummies(ddb, exchange_id="ex-seed", count=1)
    dummy_pid = DUMMY_PARTICIPANT_PREFIX + "x" * 0  # placeholder replaced below
    items = ddb.Table("SantaProof-Participants").scan()["Items"]
    dummy_pid = items[0]["participant_id"]

    # Restriction real->dummy and dummy->dummy (pair_key format giver#recipient).
    ddb.Table("SantaProof-Restrictions").put_item(Item={
        "exchange_id": "ex-seed",
        "pair_key": f"prt-real1#{dummy_pid}",
        "giver_id": "prt-real1",
        "recipient_id": dummy_pid,
        "created_at": "2026-12-01T00:00:00+00:00",
    })
    ddb.Table("SantaProof-Restrictions").put_item(Item={
        "exchange_id": "ex-seed",
        "pair_key": "prt-real1#prt-real2",
        "giver_id": "prt-real1",
        "recipient_id": "prt-real2",
        "created_at": "2026-12-01T00:00:00+00:00",
    })

    counts = cleanup_dummies(ddb, exchange_id="ex-seed")
    assert counts["restrictions"] == 1
    remaining = ddb.Table("SantaProof-Restrictions").scan()["Items"]
    assert [r["pair_key"] for r in remaining] == ["prt-real1#prt-real2"]


def test_cleanup_is_idempotent(ddb):
    _put_exchange(ddb)
    seed_dummies(ddb, exchange_id="ex-seed", count=1)
    cleanup_dummies(ddb, exchange_id="ex-seed")
    counts = cleanup_dummies(ddb, exchange_id="ex-seed")
    assert counts["participants"] == 0
    assert counts["users"] == 0


def test_mark_dropped_out_only_for_dummies(ddb):
    _put_exchange(ddb)
    seed_dummies(ddb, exchange_id="ex-seed", count=1)
    pid = ddb.Table("SantaProof-Participants").scan()["Items"][0][
        "participant_id"
    ]
    with pytest.raises(SystemExit):
        mark_dropped_out(ddb, exchange_id="ex-seed",
                         participant_id="prt-real1")
    mark_dropped_out(ddb, exchange_id="ex-seed", participant_id=pid)
    item = ddb.Table("SantaProof-Participants").get_item(
        Key={"exchange_id": "ex-seed", "participant_id": pid}
    )["Item"]
    assert item["participation_status"] == "dropped_out"


def test_display_names_are_synthetic_and_deterministic():
    a = dummy_display_name("abcdef012345")
    assert a == dummy_display_name("abcdef012345")
    assert " " in a

"""Atomic dropout — DynamoDB/Moto integration test.

Drives the real RecoveryService against DynamoDB repositories and
DynamoUnitOfWork to prove the approval-required dropout commits
participant status + proposal + STATE claim + roster_version bump in a
single TransactWriteItems request, and that a condition failure rolls
back everything.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import boto3
import pytest
from moto import mock_aws

from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    Participant,
    ParticipantStatus,
    RecoveryProposalStatus,
    RecoveryStatus,
)
from repositories.dynamodb.assignments import DynamoAssignmentRepository
from repositories.dynamodb.exchanges import DynamoExchangeRepository
from repositories.dynamodb.gifts import DynamoGiftProgressRepository
from repositories.dynamodb.participants import DynamoParticipantRepository
from repositories.dynamodb.proposals import DynamoPendingRecoveryRepository
from repositories.dynamodb.restrictions import DynamoRestrictionRepository
from repositories.dynamodb.tables import create_tables, tables_from_resource
from repositories.dynamodb.unit_of_work import DynamoUnitOfWork
from repositories.dynamodb.wishlists import DynamoWishlistRepository
from repositories.errors import NotFoundError
from security.envelope import EnvelopeCipher
from services import ConcurrentModificationError, RecoveryService

NOW = datetime(2026, 1, 1, tzinfo=UTC)
EID = "ex-1"


@pytest.fixture
def env():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        client = resource.meta.client
        create_tables(client)
        tables = tables_from_resource(resource)
        kms = boto3.client("kms", region_name="us-east-1")
        key_id = kms.create_key(Description="t")["KeyMetadata"]["KeyId"]
        cipher = EnvelopeCipher(kms, key_id=key_id)

        exchanges = DynamoExchangeRepository(tables.exchanges)
        participants = DynamoParticipantRepository(tables.participants)
        assignments = DynamoAssignmentRepository(tables.assignments, cipher)
        proposals = DynamoPendingRecoveryRepository(
            tables.recovery_proposals, cipher
        )
        uow = DynamoUnitOfWork(tables=tables, cipher=cipher)
        service = RecoveryService(
            exchanges=exchanges,
            participants=participants,
            restrictions=DynamoRestrictionRepository(tables.restrictions),
            assignments=assignments,
            wishlists=DynamoWishlistRepository(tables.wishlists, participants),
            gifts=DynamoGiftProgressRepository(tables.gift_progress),
            proposals=proposals,
            unit_of_work=uow,
        )
        yield {
            "tables": tables,
            "client": client,
            "exchanges": exchanges,
            "participants": participants,
            "assignments": assignments,
            "proposals": proposals,
            "service": service,
        }


def _seed_drawn_exchange(env):
    """CLOSED exchange, gen 1 bijection over 3 participants, and a
    purchased personalized gift on alice so the recovery plan requires
    organizer approval (same shape as the in-memory scenario)."""
    env["exchanges"].add(
        Exchange(
            exchange_id=EID, organizer_id="org", name="X",
            budget_amount=50.0, currency="USD",
            exchange_date=date(2026, 12, 25),
            status=ExchangeStatus.CLOSED, version=3,
            active_generation=1, created_at=NOW,
        )
    )
    pids = {}
    for pid, uid in (("p1", "alice"), ("p2", "bob"), ("p3", "carol")):
        env["participants"].add(
            Participant(
                participant_id=pid, exchange_id=EID, user_id=uid,
                participation_status=ParticipantStatus.JOINED,
                joined_at=NOW,
            )
        )
        pids[uid] = pid
    env["assignments"].replace_generation(
        EID, 1,
        (
            Assignment(exchange_id=EID, generation=1, giver_id="p1",
                       recipient_id="p2", created_at=NOW),
            Assignment(exchange_id=EID, generation=1, giver_id="p2",
                       recipient_id="p3", created_at=NOW),
            Assignment(exchange_id=EID, generation=1, giver_id="p3",
                       recipient_id="p1", created_at=NOW),
        ),
    )
    env["gifts"] = DynamoGiftProgressRepository(env["tables"].gift_progress)
    env["gifts"].save(
        GiftProgress(
            exchange_id=EID, giver_id=pids["alice"],
            status=GiftStatus.PURCHASED, transferability=None,
            personalized=True,
        )
    )
    return pids


def _capture_transactions(client):
    seen = []

    def _hook(**kwargs):
        params = kwargs.get("params") or {}
        if "TransactItems" in params:
            seen.append(params["TransactItems"])

    client.meta.events.register("before-parameter-build", _hook)
    return seen


def test_dropout_commits_in_single_transaction(env):
    pids = _seed_drawn_exchange(env)
    txs = _capture_transactions(env["client"])

    result = env["service"].request_dropout(
        EID, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL

    # Exactly one TransactWriteItems carrying all four writes:
    # participant Update + proposal Put + STATE Put + exchange Update.
    assert len(txs) == 1
    assert len(txs[0]) == 4
    tables_hit = {
        next(iter(item.values()))["TableName"] for item in txs[0]
    }
    assert tables_hit == {
        env["tables"].participants.name,
        env["tables"].recovery_proposals.name,
        env["tables"].exchanges.name,
    }

    # All effects persisted.
    carol = env["participants"].get(EID, pids["carol"])
    assert carol.participation_status is ParticipantStatus.DROPPED_OUT
    pending = env["proposals"].get_pending(EID)
    assert pending.status is RecoveryProposalStatus.PENDING
    exchange = env["exchanges"].get(EID)
    assert exchange.roster_version == 1


def test_condition_failure_rolls_back_everything(env):
    pids = _seed_drawn_exchange(env)
    # Pre-existing proposal item with the id the next attempt will use
    # (attempt 1 -> r0001): its Put condition fails inside the tx.
    env["tables"].recovery_proposals.put_item(
        Item={"exchange_id": EID, "proposal_id": "r0001"}
    )
    txs = _capture_transactions(env["client"])

    with pytest.raises(ConcurrentModificationError):
        env["service"].request_dropout(EID, actor_user_id="carol")

    assert len(txs) == 1  # attempted as one transaction
    carol = env["participants"].get(EID, pids["carol"])
    assert carol.participation_status is ParticipantStatus.JOINED
    with pytest.raises(NotFoundError):
        env["proposals"].get_pending(EID)
    assert env["exchanges"].get(EID).roster_version == 0

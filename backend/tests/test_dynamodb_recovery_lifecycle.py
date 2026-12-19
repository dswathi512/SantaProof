"""Atomic recovery approval / rejection / retry — DynamoDB/Moto.

Drives the real RecoveryService against DynamoDB repositories and
DynamoUnitOfWork to prove 6F.4c: approval activates the encrypted
generation, CASes the exchange, transitions the proposal and clears
the pending STATE pointer in ONE TransactWriteItems; rejection and
retry claim/resolve proposals atomically; and any stale condition
(version, roster_version, proposal status, participant status) cancels
the whole transaction with nothing persisted.
"""

from __future__ import annotations

from dataclasses import replace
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
from security.envelope import EnvelopeCipher
from services import (
    ConcurrentModificationError,
    NoPendingRecoveryError,
    RecoveryPendingError,
    RecoveryService,
    StaleProposalError,
)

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
        service = RecoveryService(
            exchanges=exchanges,
            participants=participants,
            restrictions=DynamoRestrictionRepository(tables.restrictions),
            assignments=assignments,
            wishlists=DynamoWishlistRepository(tables.wishlists, participants),
            gifts=DynamoGiftProgressRepository(tables.gift_progress),
            proposals=proposals,
            unit_of_work=DynamoUnitOfWork(tables=tables, cipher=cipher),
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


def _gen_items(env):
    return env["tables"].assignments.scan().get("Items", [])


def _exchange_item(env):
    return env["tables"].exchanges.get_item(Key={"exchange_id": EID})["Item"]


def _state_item(env):
    return env["tables"].recovery_proposals.get_item(
        Key={"exchange_id": EID, "proposal_id": "STATE"}
    ).get("Item", {})


def _capture_transactions(client):
    seen = []

    def _hook(**kwargs):
        params = kwargs.get("params") or {}
        if "TransactItems" in params:
            seen.append(params["TransactItems"])

    client.meta.events.register("before-parameter-build", _hook)
    return seen


def _seed_drawn_exchange(env, *, users=("alice", "bob", "carol"), personalized=False):
    """CLOSED exchange, gen-1 bijection over ``users``, and (when
    ``personalized``) a purchased personalized gift on the first user so
    the recovery plan requires organizer approval."""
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
    for i, uid in enumerate(users):
        pid = f"p{i + 1}"
        env["participants"].add(
            Participant(
                participant_id=pid, exchange_id=EID, user_id=uid,
                participation_status=ParticipantStatus.JOINED,
                joined_at=NOW,
            )
        )
        pids[uid] = pid
    n = len(users)
    env["assignments"].replace_generation(
        EID, 1,
        tuple(
            Assignment(
                exchange_id=EID, generation=1,
                giver_id=f"p{i + 1}",
                recipient_id=f"p{(i + 1) % n + 1}",
                created_at=NOW,
            )
            for i in range(n)
        ),
    )
    gifts = DynamoGiftProgressRepository(env["tables"].gift_progress)
    for uid, pid in pids.items():
        kwargs = {"status": GiftStatus.NOT_STARTED}
        if personalized and uid == users[0]:
            kwargs = {
                "status": GiftStatus.PURCHASED,
                "transferability": None,
                "personalized": True,
            }
        gifts.save(
            GiftProgress(exchange_id=EID, giver_id=pid, **kwargs)
        )
    env["gifts"] = gifts
    return pids


def _pending_dropout(env, drop_user="carol"):
    result = env["service"].request_dropout(
        EID, actor_user_id=drop_user, seed=1
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    return result


def _spy_on_generations(env, monkeypatch, side_effect):
    """Wrap ``assignments.list_generations`` — called by the service
    after its freshness reads but before the transaction commits — so
    ``side_effect`` can tamper with stored state inside that window."""
    original = env["assignments"].list_generations

    def spy(exchange_id):
        side_effect()
        return original(exchange_id)

    monkeypatch.setattr(env["assignments"], "list_generations", spy)


# --- approve -----------------------------------------------------------------


def test_approve_commits_in_single_transaction(env):
    pids = _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    txs = _capture_transactions(env["client"])

    result = env["service"].approve_recovery(EID, actor_user_id="org")

    assert result.status is RecoveryStatus.SUCCESS
    assert result.generation == 2
    # ONE transaction: generation Put + exchange Put + proposal Update
    # + STATE Update + participant ConditionCheck.
    assert len(txs) == 1
    kinds = [next(iter(item)) for item in txs[0]]
    assert kinds == [
        "Put", "Put", "Update", "Update", "ConditionCheck",
    ]
    tables_hit = {
        next(iter(item.values()))["TableName"] for item in txs[0]
    }
    assert tables_hit == {
        env["tables"].assignments.name,
        env["tables"].exchanges.name,
        env["tables"].recovery_proposals.name,
        env["tables"].participants.name,
    }
    check = txs[0][4]["ConditionCheck"]
    assert check["Key"] == {
        "exchange_id": {"S": EID},
        "participant_id": {"S": pids["carol"]},
    }

    # All effects persisted atomically.
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 2
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.ACTIVATED
    )
    assert "pending_proposal_id" not in _state_item(env)
    gens = {item["sort_key"] for item in _gen_items(env)}
    assert "gen#0000000002" in gens


def test_approve_stale_roster_version_rolls_back_everything(
    env, monkeypatch
):
    """Roster drift between the freshness check and the commit must
    cancel the WHOLE transaction — the exchange Put's
    ``roster_version`` condition fails, so no generation, no
    activation and no proposal transition survive."""
    _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    txs = _capture_transactions(env["client"])

    def tamper():
        item = _exchange_item(env)
        item["roster_version"] = 99
        env["tables"].exchanges.put_item(Item=item)

    _spy_on_generations(env, monkeypatch, tamper)

    with pytest.raises(ConcurrentModificationError):
        env["service"].approve_recovery(EID, actor_user_id="org")

    assert len(txs) == 1  # attempted as one transaction
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 1
    assert exchange.version == 3  # approval-required dropout: no activation
    # proposal untouched: still PENDING with the pending pointer intact
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.PENDING
    )
    assert _state_item(env)["pending_proposal_id"] == "r0001"
    gens = {item["sort_key"] for item in _gen_items(env)}
    assert "gen#0000000002" not in gens


def test_approve_stale_participant_status_rolls_back(env, monkeypatch):
    """The in-transaction participant ConditionCheck catches a status
    change that landed after the roster-signature freshness check."""
    pids = _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    txs = _capture_transactions(env["client"])

    def tamper():
        env["tables"].participants.update_item(
            Key={
                "exchange_id": EID,
                "participant_id": pids["carol"],
            },
            UpdateExpression="SET participation_status = :s",
            ExpressionAttributeValues={":s": "joined"},
        )

    _spy_on_generations(env, monkeypatch, tamper)

    with pytest.raises(ConcurrentModificationError):
        env["service"].approve_recovery(EID, actor_user_id="org")

    assert len(txs) == 1
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 1
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.PENDING
    )
    gens = {item["sort_key"] for item in _gen_items(env)}
    assert "gen#0000000002" not in gens


def test_approve_concurrent_transition_rejected(env):
    """A proposal resolved between the pending read and the commit
    fails the PENDING status condition — nothing is activated."""
    _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    # Simulate a concurrent resolution that left the STATE pointer
    # behind (clear_pending=False keeps pending_proposal_id set).
    env["proposals"].transition_status(
        EID, "r0001", RecoveryProposalStatus.REJECTED,
        clear_pending=False,
    )
    txs = _capture_transactions(env["client"])

    with pytest.raises(ConcurrentModificationError):
        env["service"].approve_recovery(EID, actor_user_id="org")

    assert len(txs) == 1
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 1
    # The losing transaction changed nothing — proposal stays REJECTED.
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.REJECTED
    )
    gens = {item["sort_key"] for item in _gen_items(env)}
    assert "gen#0000000002" not in gens


def test_approve_after_stale_marking_fails_freshness(env):
    """Version drift is still caught by the pre-transaction freshness
    check: the proposal is marked STALE and approval is refused."""
    _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    cur = env["exchanges"].get(EID)
    env["exchanges"].update(
        replace(cur, version=cur.version + 1),
        expected_version=cur.version,
    )
    with pytest.raises(StaleProposalError):
        env["service"].approve_recovery(EID, actor_user_id="org")
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.STALE
    )
    assert env["exchanges"].get(EID).active_generation == 1


# --- reject -----------------------------------------------------------------


def test_reject_commits_in_single_transaction(env):
    _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    txs = _capture_transactions(env["client"])

    env["service"].reject_recovery(EID, actor_user_id="org")

    # ONE transaction: proposal Update + STATE Update (pointer clear).
    assert len(txs) == 1
    assert len(txs[0]) == 2
    assert env["proposals"].get(EID, "r0001").status is (
        RecoveryProposalStatus.REJECTED
    )
    assert "pending_proposal_id" not in _state_item(env)
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 1
    assert {i["sort_key"] for i in _gen_items(env)} == {
        "gen#0000000001"
    }


def test_double_reject_and_approve_after_reject(env):
    _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    env["service"].reject_recovery(EID, actor_user_id="org")
    # pending pointer cleared -> organizer calls find nothing pending
    for call in (
        lambda: env["service"].reject_recovery(EID, actor_user_id="org"),
        lambda: env["service"].approve_recovery(EID, actor_user_id="org"),
    ):
        with pytest.raises(NoPendingRecoveryError):
            call()


# --- retry ------------------------------------------------------------------


def test_retry_claims_new_proposal_atomically_then_approve(env):
    pids = _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    env["service"].reject_recovery(EID, actor_user_id="org")
    txs = _capture_transactions(env["client"])

    result = env["service"].retry_recovery(
        EID, actor_user_id="org",
        participant_id=pids["carol"], seed=1,
    )

    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    # ONE transaction: proposal Put + STATE Update — the pending slot
    # claim and attempt advance are atomic, so a concurrent retry
    # cannot create a second active proposal.
    assert len(txs) == 1
    assert len(txs[0]) == 2
    pending = env["proposals"].get_pending(EID)
    assert pending.proposal_id == "r0002"
    assert pending.attempt == 2
    state = _state_item(env)
    assert state["pending_proposal_id"] == "r0002"
    assert state["next_attempt"] == 3
    # history retained: r0001 REJECTED, r0002 PENDING
    history = env["proposals"].list_history(EID)
    assert [h.status for h in history] == [
        RecoveryProposalStatus.REJECTED,
        RecoveryProposalStatus.PENDING,
    ]

    env["service"].approve_recovery(EID, actor_user_id="org")
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 2
    assert env["proposals"].get(EID, "r0002").status is (
        RecoveryProposalStatus.ACTIVATED
    )


def test_retry_while_pending_rejected(env):
    pids = _seed_drawn_exchange(env, personalized=True)
    _pending_dropout(env)
    with pytest.raises(RecoveryPendingError):
        env["service"].retry_recovery(
            EID, actor_user_id="org",
            participant_id=pids["carol"],
        )


def test_retry_without_approval_activates_in_one_transaction(env):
    """A retry whose plan needs no approval persists the generation
    and activates the exchange atomically — and does NOT bump
    roster_version (the retry itself changes no roster state).

    Setup mirrors the post-failure state retry exists for: the
    participant is DROPPED_OUT, the active generation still covers
    them, and no proposal is pending."""
    users = ("alice", "bob", "carol", "dave", "erin", "frank")
    pids = _seed_drawn_exchange(env, users=users)
    env["participants"].update_status(
        EID, pids["frank"], ParticipantStatus.DROPPED_OUT
    )

    txs = _capture_transactions(env["client"])
    retry = env["service"].retry_recovery(
        EID, actor_user_id="org",
        participant_id=pids["frank"], seed=1,
    )

    assert retry.status is RecoveryStatus.SUCCESS
    assert retry.generation == 2
    # ONE transaction: generation Put + exchange Put (version CAS +
    # roster_version expectation, no bump).
    assert len(txs) == 1
    assert len(txs[0]) == 2
    exchange = env["exchanges"].get(EID)
    assert exchange.active_generation == 2
    assert exchange.roster_version == 0
    assert "gen#0000000002" in {
        item["sort_key"] for item in _gen_items(env)
    }

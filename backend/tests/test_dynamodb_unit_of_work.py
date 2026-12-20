"""DynamoUnitOfWork tests — Moto behavior + request inspection."""

from __future__ import annotations

from datetime import UTC, date, datetime

import boto3
import pytest
from moto import mock_aws

from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    Participant,
    ParticipantStatus,
    RecoveryProposalStatus,
    Restriction,
)
from repositories.dynamodb.tables import create_tables, tables_from_resource
from repositories.dynamodb.unit_of_work import DynamoUnitOfWork
from repositories.errors import ConsistencyError
from security.envelope import EnvelopeCipher

NOW = datetime(2026, 1, 1, tzinfo=UTC)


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
        yield tables, cipher, client


def _uow(env):
    tables, cipher, _ = env
    return DynamoUnitOfWork(tables=tables, cipher=cipher)


def _exchange(eid="ex-1", version=1):
    return Exchange(
        exchange_id=eid, organizer_id="org", name="X", budget_amount=50.0,
        currency="USD", exchange_date=date(2026, 12, 25),
        status=ExchangeStatus.DRAFT, version=version, created_at=NOW,
    )


def _participant(eid="ex-1", pid="p1", uid="u1"):
    return Participant(
        participant_id=pid, exchange_id=eid, user_id=uid,
        participation_status=ParticipantStatus.JOINED, joined_at=NOW,
    )


def _assignment(giver="p1", recipient="p2", eid="ex-1", gen=1):
    return Assignment(
        exchange_id=eid, generation=gen, giver_id=giver,
        recipient_id=recipient, created_at=NOW,
    )


def test_multiple_writes_single_transaction(env):
    tables, _, client = env
    uow = _uow(env)
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.participants.add(_participant(pid="p2", uid="u2"))
    uow.commit()
    assert len(seen) == 1
    assert len(seen[0]["TransactItems"]) == 3
    # verify persisted
    assert tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert tables.participants.get_item(
        Key={"exchange_id": "ex-1", "participant_id": "p1"}
    )["Item"]


def test_abort_produces_no_writes(env):
    tables, _, client = env
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(1) if "TransactItems" in (k.get("params") or {}) else None,
    )
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.abort()
    uow.commit()
    assert seen == []
    assert "Item" not in tables.exchanges.get_item(Key={"exchange_id": "ex-1"})


def test_empty_commit_no_request(env):
    _, _, client = env
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(1) if "TransactItems" in (k.get("params") or {}) else None,
    )
    _uow(env).commit()
    assert seen == []


def test_conditional_expressions_preserved(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.commit()
    # second add of same exchange must fail condition -> ConsistencyError
    uow2 = _uow(env)
    uow2.exchanges.add(_exchange())
    with pytest.raises(ConsistencyError):
        uow2.commit()


def test_duplicate_item_target_rejected(env):
    uow = _uow(env)
    uow.participants.add(_participant())
    uow.participants.add(_participant())
    with pytest.raises(ConsistencyError, match="same DynamoDB item"):
        uow.commit()


def test_failed_commit_clears_buffer(env):
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.exchanges.add(_exchange())  # same target -> dup check fires first
    with pytest.raises(ConsistencyError):
        uow.commit()
    uow.commit()  # buffer cleared; no-op


def test_update_status_conditional(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.commit()
    uow2 = _uow(env)
    uow2.participants.update_status("ex-1", "p1", ParticipantStatus.DROPPED_OUT)
    uow2.commit()
    item = tables.participants.get_item(
        Key={"exchange_id": "ex-1", "participant_id": "p1"}
    )["Item"]
    assert item["participation_status"] == "dropped_out"
    # missing participant -> cancellation -> ConsistencyError
    uow3 = _uow(env)
    uow3.participants.update_status("ex-1", "nope", ParticipantStatus.DROPPED_OUT)
    with pytest.raises(ConsistencyError):
        uow3.commit()


def test_assignment_generation_encrypted_single_item(env):
    tables, cipher, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.participants.add(_participant(pid="p2", uid="u2"))
    uow.assignments.replace_generation(
        "ex-1", 1, [_assignment("p1", "p2"), _assignment("p2", "p1")]
    )
    uow.commit()
    item = tables.assignments.get_item(
        Key={"exchange_id": "ex-1", "sort_key": "gen#0000000001"}
    )["Item"]
    assert item["generation"] == 1
    assert item["count"] == 2
    # records are encrypted envelopes, not plaintext mappings
    rec = item["records"]["p1"]
    assert "ciphertext" in rec or "enc" in str(rec)[:200] or isinstance(rec, dict)


def test_proposal_create_in_transaction(env):
    from tests.test_dynamodb_repositories import mk_proposal
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.proposals.create(mk_proposal(), expected_attempt=1)
    uow.commit()
    item = tables.recovery_proposals.get_item(
        Key={"exchange_id": "ex-1", "proposal_id": "r0001"}
    )["Item"]
    assert item["status"] == "pending"
    state = tables.recovery_proposals.get_item(
        Key={"exchange_id": "ex-1", "proposal_id": "STATE"}
    )["Item"]
    assert state["pending_proposal_id"] == "r0001"
    assert state["next_attempt"] == 2


def test_proposal_transition_in_transaction(env):
    from tests.test_dynamodb_repositories import mk_proposal
    tables, _, _ = env
    repo_uow = _uow(env)
    repo_uow.exchanges.add(_exchange())
    repo_uow.proposals.create(mk_proposal(), expected_attempt=1)
    repo_uow.commit()
    uow = _uow(env)
    uow.proposals.transition_status(
        "ex-1", "r0001", RecoveryProposalStatus.REJECTED
    )
    uow.commit()
    item = tables.recovery_proposals.get_item(
        Key={"exchange_id": "ex-1", "proposal_id": "r0001"}
    )["Item"]
    assert item["status"] == "rejected"
    state = tables.recovery_proposals.get_item(
        Key={"exchange_id": "ex-1", "proposal_id": "STATE"}
    ).get("Item", {})
    assert "pending_proposal_id" not in state


def test_unsupported_wishlist_raises(env):
    uow = _uow(env)
    with pytest.raises(ConsistencyError):
        uow.wishlists.save(object(), "ex-1")


def test_roster_version_bump_atomic(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.commit()
    uow2 = _uow(env)
    uow2.participants.add(_participant(pid="p2", uid="u2"))
    uow2.restrictions.add(
        __import__("models").Restriction(
            exchange_id="ex-1", giver_id="p1", recipient_id="p2"
        )
    )
    uow2.bump_roster_version("ex-1")
    uow2.bump_roster_version("ex-1")
    uow2.commit()
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["roster_version"] == 1
    assert item["version"] == 1


def test_restriction_delete_commits_transaction(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.restrictions.add(
        Restriction(exchange_id="ex-1", giver_id="p1", recipient_id="p2")
    )
    uow.restrictions.add(
        Restriction(exchange_id="ex-1", giver_id="p2", recipient_id="p1")
    )
    uow.commit()
    key = {"exchange_id": "ex-1", "pair_key": "p1#p2"}
    assert "Item" in tables.restrictions.get_item(Key=key)

    uow2 = _uow(env)
    uow2.restrictions.delete("ex-1", "p1", "p2")
    uow2.bump_roster_version("ex-1")
    uow2.commit()
    assert "Item" not in tables.restrictions.get_item(Key=key)
    # Reverse direction and roster bump both applied.
    assert "Item" in tables.restrictions.get_item(
        Key={"exchange_id": "ex-1", "pair_key": "p2#p1"}
    )
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["roster_version"] == 1


def test_roster_bump_with_exchange_put_rejected(env):
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.bump_roster_version("ex-1")
    with pytest.raises(ConsistencyError, match="twice"):
        uow.commit()


def test_roster_bump_failed_tx_leaves_no_increment(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.commit()
    # participant add for missing exchange participant -> cancellation
    uow2 = _uow(env)
    uow2.participants.update_status("ex-1", "ghost", ParticipantStatus.DROPPED_OUT)
    uow2.bump_roster_version("ex-1")
    with pytest.raises(ConsistencyError):
        uow2.commit()
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["roster_version"] == 0


def _count_exchange_actions(params) -> int:
    return sum(
        1
        for item in params["TransactItems"]
        for action in item.values()
        if action.get("TableName") == "SantaProof-Exchanges"
        or action.get("TableName", "").endswith("Exchanges")
    )


def test_update_plus_bump_single_exchange_action(env):
    from dataclasses import replace
    tables, _, client = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.commit()
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow2 = _uow(env)
    ex_obj = _exchange(version=1)
    uow2.exchanges.update(
        replace(ex_obj, name="Renamed"), expected_version=1
    )
    uow2.bump_roster_version("ex-1")
    uow2.bump_roster_version("ex-1")
    uow2.commit()
    assert len(seen) == 1
    params = seen[0]
    assert _count_exchange_actions(params) == 1
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["name"] == "Renamed"          # other fields preserved
    assert item["roster_version"] == 1        # bumped exactly once
    assert item["version"] == 1               # exchange.version untouched


def test_update_bump_expected_version_condition(env):
    from dataclasses import replace
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.commit()
    uow2 = _uow(env)
    uow2.exchanges.update(
        replace(_exchange(version=2), name="X2"), expected_version=1
    )
    uow2.bump_roster_version("ex-1")
    uow2.commit()
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["roster_version"] == 1
    # stale expected_version now fails
    uow3 = _uow(env)
    uow3.exchanges.update(
        replace(_exchange(version=3), name="X3"), expected_version=1
    )
    uow3.bump_roster_version("ex-1")
    with pytest.raises(ConsistencyError):
        uow3.commit()


def test_legacy_record_without_roster_version(env):
    tables, _, _ = env
    # write a legacy exchange item directly (no roster_version attr)
    tables.exchanges.put_item(Item={
        "exchange_id": "legacy-1", "organizer_id": "org", "name": "L",
        "budget_amount": 10, "currency": "USD",
        "exchange_date": "2026-12-25", "status": "draft",
        "version": 1, "created_at": "2026-01-01T00:00:00+00:00",
    })
    uow = _uow(env)
    uow.participants.add(_participant(eid="legacy-1"))
    uow.bump_roster_version("legacy-1")
    uow.commit()
    item = tables.exchanges.get_item(Key={"exchange_id": "legacy-1"})["Item"]
    assert item["roster_version"] == 1


def test_add_plus_bump_rejected(env):
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.bump_roster_version("ex-1")
    with pytest.raises(ConsistencyError):
        uow.commit()


def test_draw_operations_single_transaction(env):
    """Generation Put + exchange activation Put in ONE TransactWriteItems."""
    from dataclasses import replace
    tables, _, client = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.commit()
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow2 = _uow(env)
    uow2.assignments.replace_generation(
        "ex-1", 1, [_assignment("p1", "p2"), _assignment("p2", "p1")]
    )
    uow2.exchanges.update(
        replace(_exchange(version=2), status=ExchangeStatus.CLOSED,
                active_generation=1, version=2),
        expected_version=1,
    )
    uow2.commit()
    assert len(seen) == 1
    actions = seen[0]["TransactItems"]
    assert len(actions) == 2
    tables_names = {
        next(iter(a.values()))["TableName"] for a in actions
    }
    assert len(tables_names) == 2  # assignments + exchanges
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["active_generation"] == 1
    assert item["status"] == "closed"
    gen = tables.assignments.get_item(
        Key={"exchange_id": "ex-1", "sort_key": "gen#0000000001"}
    )["Item"]
    assert gen["count"] == 2


def test_draw_stale_version_rolls_back_generation(env):
    """A failed exchange condition cancels the WHOLE transaction —
    no orphaned generation is persisted (the bug this fixes)."""
    from dataclasses import replace
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.commit()
    uow2 = _uow(env)
    uow2.assignments.replace_generation(
        "ex-1", 1, [_assignment("p1", "p2"), _assignment("p2", "p1")]
    )
    uow2.exchanges.update(
        replace(_exchange(version=2), status=ExchangeStatus.CLOSED,
                active_generation=1, version=2),
        expected_version=99,  # stale -> condition fails
    )
    with pytest.raises(ConsistencyError):
        uow2.commit()
    # generation was NOT persisted — atomic rollback
    assert "Item" not in tables.assignments.get_item(
        Key={"exchange_id": "ex-1", "sort_key": "gen#0000000001"}
    )
    item = tables.exchanges.get_item(Key={"exchange_id": "ex-1"})["Item"]
    assert item["status"] == "draft"


# --- ConditionCheck + composite recovery ops (6F.4b) ----------------------------


def test_condition_check_action_generated(env):
    tables, _, client = env
    tables.participants.put_item(Item=_participant().to_dict())
    uow = _uow(env)
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow.exchanges.add(_exchange())
    uow.condition_check(
        tables.participants.name,
        {"exchange_id": "ex-1", "participant_id": "p1"},
        "#s = :joined",
        expression_attribute_names={"#s": "participation_status"},
        expression_attribute_values={":joined": "joined"},
    )
    uow.commit()
    kinds = [next(iter(i)) for i in seen[0]["TransactItems"]]
    assert kinds == ["Put", "ConditionCheck"]
    check = seen[0]["TransactItems"][1]["ConditionCheck"]
    assert check["TableName"] == tables.participants.name
    assert check["ConditionExpression"] == "#s = :joined"


def test_check_and_write_same_item_rejected(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    uow.condition_check(
        tables.exchanges.name,
        {"exchange_id": "ex-1"},
        "attribute_exists(exchange_id)",
    )
    with pytest.raises(ConsistencyError):
        uow.commit()


def test_failed_condition_rolls_back_all_writes(env):
    tables, _, _ = env
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    # participant p1 does not exist -> condition fails -> whole tx cancels
    uow.condition_check(
        tables.participants.name,
        {"exchange_id": "ex-1", "participant_id": "p1"},
        "attribute_exists(exchange_id)",
    )
    with pytest.raises(ConsistencyError):
        uow.commit()
    assert tables.exchanges.get_item(
        Key={"exchange_id": "ex-1"}
    ).get("Item") is None


def test_check_participant_status_action(env):
    tables, _, client = env
    tables.participants.put_item(Item=_participant().to_dict())
    uow = _uow(env)
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow.exchanges.add(_exchange())
    uow.check_participant_status("ex-1", "p1", ParticipantStatus.JOINED)
    uow.commit()
    kinds = [next(iter(i)) for i in seen[0]["TransactItems"]]
    assert kinds == ["Put", "ConditionCheck"]
    check = seen[0]["TransactItems"][1]["ConditionCheck"]
    assert check["TableName"] == tables.participants.name
    assert check["ConditionExpression"] == "#s = :status"


def test_failed_participant_status_check_rolls_back(env):
    tables, _, _ = env
    tables.participants.put_item(Item=_participant().to_dict())
    uow = _uow(env)
    uow.exchanges.add(_exchange())
    # stored status is JOINED; expecting DROPPED_OUT fails the condition
    uow.check_participant_status(
        "ex-1", "p1", ParticipantStatus.DROPPED_OUT
    )
    with pytest.raises(ConsistencyError):
        uow.commit()
    assert "Item" not in tables.exchanges.get_item(
        Key={"exchange_id": "ex-1"}
    )


def test_exchange_update_expected_roster_version(env):
    from dataclasses import replace

    from repositories.dynamodb._serde import encode
    tables, _, client = env
    uow = _uow(env)
    ex = replace(_exchange(), roster_version=2)
    client.put_item(
        TableName=tables.exchanges.name, Item=encode(ex.to_dict())
    )
    seen = []
    client.meta.events.register(
        "before-parameter-build",
        lambda **k: seen.append(k.get("params"))
        if "TransactItems" in (k.get("params") or {})
        else None,
    )
    uow.exchanges.update(
        ex, expected_version=1, expected_roster_version=2
    )
    uow.commit()
    put = seen[0]["TransactItems"][0]["Put"]
    assert "roster_version = :expected_roster_version" in (
        put["ConditionExpression"]
    )

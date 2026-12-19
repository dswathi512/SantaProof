"""KMS envelope-encryption tests (Phase 6C).

Covers the EnvelopeCipher directly (round-trips, nonce uniqueness,
AAD/identity binding, tamper detection, KMS failures) and the
encrypted DynamoDB adapters (no plaintext persistence, per-record
decryption, metadata-only history listing).
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import boto3
import pytest
from moto import mock_aws

from models import (
    Assignment,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryProposal,
    RecoveryProposalStatus,
    RecoveryProposalSummary,
    RecoveryResult,
    RecoveryStatus,
)
from repositories import ConsistencyError, NotFoundError
from repositories.dynamodb import (
    DynamoAssignmentRepository,
    DynamoPendingRecoveryRepository,
    create_tables,
    proposal_id_for_attempt,
    tables_from_resource,
)
from repositories.dynamodb._serde import item_size_bytes
from security import (
    ALG,
    VERSION,
    DecryptionError,
    EncryptionError,
    EnvelopeCipher,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
TODAY = date(2026, 12, 25)
EX1 = "ex-1"


@pytest.fixture
def env():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="ap-south-1")
        kms = boto3.client("kms", region_name="ap-south-1")
        key_id = kms.create_key(Description="test key")["KeyMetadata"]["KeyId"]
        cipher = EnvelopeCipher(kms, key_id=key_id)
        create_tables(resource.meta.client)
        tables = tables_from_resource(resource)
        yield SimpleNamespace(
            kms=kms,
            key_id=key_id,
            cipher=cipher,
            tables=tables,
            assignments=DynamoAssignmentRepository(tables.assignments, cipher),
            proposals=DynamoPendingRecoveryRepository(
                tables.recovery_proposals, cipher
            ),
        )


def _cycle(generation=1, exchange_id=EX1):
    return [
        Assignment(exchange_id, "p1", "p2", generation, NOW),
        Assignment(exchange_id, "p2", "p3", generation, NOW),
        Assignment(exchange_id, "p3", "p1", generation, NOW),
    ]


def _proposal(attempt=1, **overrides):
    kwargs = dict(
        exchange_id=EX1,
        proposal_id=proposal_id_for_attempt(attempt),
        attempt=attempt,
        status=RecoveryProposalStatus.PENDING,
        dropped_participant_id="p3",
        base_version=3,
        base_generation=1,
        roster_signature=((("p1", "joined"),), (), ()),
        plan_generation=2,
        assignments=tuple(_cycle(generation=2)),
        changed_count=3,
        privacy_risk=PrivacyRisk.LOW,
        purchase_disruption=PurchaseDisruption.NONE,
        gift_issues=(),
        privacy_exceptions=(),
        requires_organizer_approval=True,
        result=RecoveryResult(
            status=RecoveryStatus.REQUIRES_APPROVAL,
            generation=2,
            privacy_risk=PrivacyRisk.LOW,
            purchase_disruption=PurchaseDisruption.NONE,
            changed_count=3,
            gift_issues=[],
            privacy_exceptions=[],
            requires_organizer_approval=True,
        ),
        created_at=NOW,
    )
    kwargs.update(overrides)
    return RecoveryProposal(**kwargs)


def _raw_item(table, key):
    return table.get_item(Key=key, ConsistentRead=True).get("Item")


# --- cipher unit behavior ---------------------------------------------------


def test_assignment_encrypt_decrypt_roundtrip(env):
    payload = _cycle()[0].to_dict()
    meta = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload=payload
    )
    assert meta["v"] == VERSION and meta["alg"] == ALG
    assert meta["scope"] == "assignment"
    out = env.cipher.decrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", meta=meta
    )
    assert out == payload


def test_unique_nonce_per_record(env):
    metas = [
        env.cipher.encrypt_assignment(
            exchange_id=EX1,
            generation=1,
            giver_id=g,
            payload={"giver_id": g},
        )
        for g in ("p1", "p2", "p3")
    ]
    nonces = {m["nonce"] for m in metas}
    assert len(nonces) == 3
    assert len({m["ciphertext"] for m in metas}) == 3


def test_dek_reuse_within_generation(env):
    m1 = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload={"a": 1}
    )
    m2 = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p2", payload={"a": 2}
    )
    # Same generation DEK -> identical encrypted DEK blob.
    assert m1["dek"] == m2["dek"]
    # Different generation -> different DEK.
    m3 = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=2, giver_id="p1", payload={"a": 1}
    )
    assert m3["dek"] != m1["dek"]


def test_proposal_uses_separate_key_scope(env):
    pmeta = env.cipher.encrypt_proposal(
        exchange_id=EX1, proposal_id="r0001", payload={"x": 1}
    )
    ameta = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload={"x": 1}
    )
    assert pmeta["dek"] != ameta["dek"]
    assert pmeta["scope"] == "proposal"
    # Cross-scope decrypt must fail.
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_assignment(
            exchange_id=EX1, generation=1, giver_id="p1", meta=pmeta
        )


def test_wrong_identity_rejected(env):
    meta = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload={"a": 1}
    )
    for kwargs in (
        {"exchange_id": "ex-2", "generation": 1, "giver_id": "p1"},
        {"exchange_id": EX1, "generation": 2, "giver_id": "p1"},
        {"exchange_id": EX1, "generation": 1, "giver_id": "p2"},
    ):
        with pytest.raises(DecryptionError):
            env.cipher.decrypt_assignment(meta=meta, **kwargs)


def test_tamper_detection(env):
    meta = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload={"a": 1}
    )
    for field in ("ciphertext", "nonce", "dek"):
        tampered = dict(meta)
        raw = bytearray(base64.b64decode(tampered[field]))
        raw[0] ^= 0xFF
        tampered[field] = base64.b64encode(bytes(raw)).decode()
        with pytest.raises(DecryptionError):
            env.cipher.decrypt_assignment(
                exchange_id=EX1, generation=1, giver_id="p1", meta=tampered
            )


def test_malformed_and_missing_metadata(env):
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_assignment(
            exchange_id=EX1, generation=1, giver_id="p1", meta=None
        )
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_assignment(
            exchange_id=EX1,
            generation=1,
            giver_id="p1",
            meta={"v": 99, "alg": ALG},
        )
    meta = env.cipher.encrypt_assignment(
        exchange_id=EX1, generation=1, giver_id="p1", payload={"a": 1}
    )
    del meta["dek"]
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_assignment(
            exchange_id=EX1, generation=1, giver_id="p1", meta=meta
        )


def test_kms_failure_fails_closed(env):
    # Disabling the key makes KMS calls fail.
    env.kms.disable_key(KeyId=env.key_id)
    with pytest.raises((EncryptionError, DecryptionError)):
        env.cipher.encrypt_assignment(
            exchange_id="ex-kms", generation=1, giver_id="p1",
            payload={"a": 1},
        )


def test_proposal_roundtrip_and_wrong_id(env):
    payload = {"plan_generation": 2, "assignments": [{"giver_id": "p1"}]}
    meta = env.cipher.encrypt_proposal(
        exchange_id=EX1, proposal_id="r0001", payload=payload
    )
    assert env.cipher.decrypt_proposal(
        exchange_id=EX1, proposal_id="r0001", meta=meta
    ) == payload
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_proposal(
            exchange_id=EX1, proposal_id="r0002", meta=meta
        )
    with pytest.raises(DecryptionError):
        env.cipher.decrypt_proposal(
            exchange_id="ex-2", proposal_id="r0001", meta=meta
        )


# --- adapter integration ----------------------------------------------------


def test_assignments_stored_encrypted(env):
    env.assignments.replace_generation(EX1, 1, _cycle())
    raw = _raw_item(
        env.tables.assignments,
        {"exchange_id": EX1, "sort_key": "gen#0000000001"},
    )
    # One item per generation; per-giver records live under `records`.
    assert set(raw["records"].keys()) == {"p1", "p2", "p3"}
    # No plaintext mapping fields anywhere in the item.
    assert "recipient_id" not in str(raw)
    enc = raw["records"]["p1"]
    assert '"giver_id"' not in str(enc.get("ciphertext", ""))
    assert enc["scope"] == "assignment" and enc["generation"] == 1
    # The stored DEK is a KMS ciphertext blob reference, never raw key
    # material.
    assert isinstance(enc["dek"], str)

    # Repository reads decrypt transparently.
    got = env.assignments.get_for_giver(EX1, 1, "p1")
    assert got.recipient_id == "p2"
    assert env.assignments.get_for_recipient(EX1, 1, "p3").giver_id == "p2"
    assert len(env.assignments.get_generation(EX1, 1)) == 3


def test_assignment_decrypt_only_requested_record(env):
    env.assignments.replace_generation(EX1, 1, _cycle())
    # Corrupt one record's ciphertext; only reads touching it fail.
    env.tables.assignments.update_item(
        Key={"exchange_id": EX1, "sort_key": "gen#0000000001"},
        UpdateExpression="SET records.p2.ciphertext = :c",
        ExpressionAttributeValues={":c": "AAAA"},
    )
    # Untouched giver still decrypts fine.
    assert env.assignments.get_for_giver(EX1, 1, "p1").recipient_id == "p2"
    with pytest.raises(ConsistencyError):
        env.assignments.get_for_giver(EX1, 1, "p2")
    with pytest.raises(ConsistencyError):
        env.assignments.get_generation(EX1, 1)


def test_proposal_stored_encrypted(env):
    env.proposals.create(_proposal(attempt=1), expected_attempt=1)
    raw = _raw_item(
        env.tables.recovery_proposals,
        {"exchange_id": EX1, "proposal_id": "r0001"},
    )
    # Lifecycle + organizer-safe fields remain plaintext for queries.
    assert raw["status"] == "pending"
    assert raw["attempt"] == 1
    assert "result" in raw and "roster_signature" in raw
    # The mapping and plan internals are NOT plaintext.
    assert "assignments" not in raw
    # No serialized plan/mapping structure survives in plaintext form.
    assert '"giver_id"' not in str(raw)
    assert raw["enc"]["scope"] == "proposal"

    pending = env.proposals.get_pending(EX1)
    assert pending.assignments == tuple(_cycle(generation=2))
    assert pending.plan_generation == 2


def test_history_listing_does_not_decrypt(env):
    env.proposals.create(_proposal(attempt=1), expected_attempt=1)
    env.proposals.transition_status(
        EX1, "r0001", RecoveryProposalStatus.REJECTED
    )
    env.proposals.create(_proposal(attempt=2), expected_attempt=2)

    class NoDecryptCipher:
        def decrypt_proposal(self, **kwargs):  # pragma: no cover
            raise AssertionError("list_history must not decrypt")

        def decrypt_assignment(self, **kwargs):  # pragma: no cover
            raise AssertionError("list_history must not decrypt")

    spy_repo = DynamoPendingRecoveryRepository(
        env.tables.recovery_proposals, NoDecryptCipher()
    )
    history = spy_repo.list_history(EX1)
    assert [s.proposal_id for s in history] == ["r0001", "r0002"]
    # Summaries are a distinct type — no mapping material exists on them.
    assert all(isinstance(s, RecoveryProposalSummary) for s in history)
    assert all(not hasattr(s, "assignments") for s in history)
    assert history[0].status is RecoveryProposalStatus.REJECTED
    assert history[0].result.status is RecoveryStatus.REQUIRES_APPROVAL


def test_proposal_tamper_fails_closed(env):
    env.proposals.create(_proposal(attempt=1), expected_attempt=1)
    env.tables.recovery_proposals.update_item(
        Key={"exchange_id": EX1, "proposal_id": "r0001"},
        UpdateExpression="SET enc.ciphertext = :c",
        ExpressionAttributeValues={":c": "AAAA"},
    )
    with pytest.raises(ConsistencyError):
        env.proposals.get_pending(EX1)


def _gen_items(env, generation, exchange_id=EX1):
    items = []
    kwargs = {
        "KeyConditionExpression": (
            "exchange_id = :ex AND begins_with(sort_key, :p)"
        ),
        "ExpressionAttributeValues": {
            ":ex": exchange_id,
            ":p": f"gen#{generation:010d}",
        },
        "ConsistentRead": True,
    }
    while True:
        resp = env.tables.assignments.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            return items
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def _fresh_cipher(env):
    """A brand-new cipher instance simulating another process."""
    kms2 = boto3.client("kms", region_name="ap-south-1")
    return EnvelopeCipher(kms2, key_id=env.key_id)


def test_generation_shares_one_wrapped_dek(env):
    env.assignments.replace_generation(EX1, 1, _cycle())
    blobs = {
        enc["dek"]
        for item in _gen_items(env, 1)
        for enc in (item.get("records") or {}).values()
    }
    assert len(blobs) == 1


def test_fresh_process_decrypts_without_prior_state(env):
    """A new cipher instance with empty caches decrypts every record —
    decryption depends only on persisted metadata + KMS, never on the
    encrypting process or a warm cache."""
    env.assignments.replace_generation(EX1, 1, _cycle())
    cipher2 = _fresh_cipher(env)
    repo2 = DynamoAssignmentRepository(env.tables.assignments, cipher2)
    assert len(repo2.get_generation(EX1, 1)) == 3
    assert repo2.get_for_giver(EX1, 1, "p1").recipient_id == "p2"
    assert repo2.get_for_recipient(EX1, 1, "p1").giver_id == "p3"


def test_sequential_replace_by_another_instance_stays_uniform(env):
    """Replacing a generation from a different cipher instance yields a
    uniformly re-encrypted generation — old DEK material is gone with
    the deleted records."""
    env.assignments.replace_generation(EX1, 1, _cycle())
    cipher2 = _fresh_cipher(env)
    repo2 = DynamoAssignmentRepository(env.tables.assignments, cipher2)
    repo2.replace_generation(EX1, 1, _cycle())
    assert len(repo2.get_generation(EX1, 1)) == 3
    blobs = {
        enc["dek"]
        for item in _gen_items(env, 1)
        for enc in (item.get("records") or {}).values()
    }
    assert len(blobs) == 1


def test_replace_smaller_generation_deletes_stale_records(env):
    env.assignments.replace_generation(EX1, 1, _cycle())
    env.assignments.replace_generation(
        EX1,
        1,
        [
            Assignment(EX1, "p1", "p2", 1, NOW),
            Assignment(EX1, "p2", "p1", 1, NOW),
        ],
    )
    gen = env.assignments.get_generation(EX1, 1)
    assert len(gen) == 2
    # The dropped p3 record must be gone, not left as a stale decryptable.
    assert env.assignments.get_for_giver(EX1, 1, "p3") is None
    assert env.assignments.get_for_recipient(EX1, 1, "p3") is None


def _big_cycle(prefix, n, generation=1, exchange_id=EX1):
    ids = [f"{prefix}{i}" for i in range(n)]
    return [
        Assignment(exchange_id, ids[i], ids[(i + 1) % n], generation, NOW)
        for i in range(n)
    ]


def test_disjoint_concurrent_replaces_cannot_mix(env):
    """Review scenario: two cipher instances write disjoint giver sets
    to the same generation. A generation is ONE item, so the result is
    always a single complete bijection — never a mixture."""
    cipher2 = _fresh_cipher(env)
    repo2 = DynamoAssignmentRepository(env.tables.assignments, cipher2)
    env.assignments.replace_generation(
        EX1, 1,
        [
            Assignment(EX1, "alice", "bob", 1, NOW),
            Assignment(EX1, "bob", "alice", 1, NOW),
        ],
    )
    repo2.replace_generation(
        EX1, 1,
        [
            Assignment(EX1, "charlie", "david", 1, NOW),
            Assignment(EX1, "david", "charlie", 1, NOW),
        ],
    )
    gen = env.assignments.get_generation(EX1, 1)
    givers = {a.giver_id for a in gen}
    assert givers in ({"alice", "bob"}, {"charlie", "david"})
    assert len(gen) == 2


def test_max_size_disjoint_replace_within_limits(env):
    """Review scenario: 50 existing + 50 disjoint new records. With
    single-item generations there is no transaction-action limit — the
    only bound is item size, far above 50 encrypted records."""
    env.assignments.replace_generation(EX1, 1, _big_cycle("a", 50))
    cipher2 = _fresh_cipher(env)
    repo2 = DynamoAssignmentRepository(env.tables.assignments, cipher2)
    repo2.replace_generation(EX1, 1, _big_cycle("b", 50))
    gen = repo2.get_generation(EX1, 1)
    assert len(gen) == 50
    assert {a.giver_id for a in gen} == {f"b{i}" for i in range(50)}


def test_item_size_counts_attributevalue_overhead():
    """The guard must measure the serialized AttributeValue form —
    including type wrappers — not the plain dict."""
    item = {"exchange_id": "ex-1", "records": {"g1": {"nonce": "x" * 100}}}
    assert item_size_bytes(item) > len(json.dumps(item, default=str))


def test_oversized_generation_rejected_before_write(env):
    """A generation whose encrypted item exceeds the guard is rejected
    before any DynamoDB call — nothing is persisted."""
    big_recipients = [f"r{i}-" + "x" * 8000 for i in range(50)]
    assignments = [
        Assignment(EX1, f"g{i}", big_recipients[i], 1, NOW)
        for i in range(50)
    ]
    # Sanity: this is a valid bijection — rejection is size-driven.
    assert len({a.giver_id for a in assignments}) == 50
    with pytest.raises(ConsistencyError):
        env.assignments.replace_generation(EX1, 1, assignments)
    with pytest.raises(NotFoundError):
        env.assignments.get_generation(EX1, 1)


def test_max_size_generation_succeeds(env):
    """A valid 50-participant generation fits comfortably and reads
    back correctly."""
    env.assignments.replace_generation(EX1, 1, _big_cycle("p", 50))
    gen = env.assignments.get_generation(EX1, 1)
    assert len(gen) == 50
    assert env.assignments.get_for_giver(EX1, 1, "p0").recipient_id == "p1"
    assert env.assignments.get_for_recipient(EX1, 1, "p25").giver_id == "p24"

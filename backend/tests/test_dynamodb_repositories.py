"""Moto-backed tests for the DynamoDB repository adapters (Phase 6B).

Covers every adapter's CRUD, conditional-write and error behavior, the
assignment generation layout (record + marker items, consistent
recipient lookup), and durable recovery-proposal persistence including
the one-pending invariant and attempt counter.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace

import boto3
import pytest
from moto import mock_aws

from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    GiftTransferability,
    Participant,
    ParticipantStatus,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryProposal,
    RecoveryProposalStatus,
    RecoveryResult,
    RecoveryStatus,
    Restriction,
    User,
    Wishlist,
    WishlistItem,
)
from repositories import (
    ConsistencyError,
    DuplicateError,
    InMemoryPendingRecoveryRepository,
    NotFoundError,
    VersionConflictError,
)
from repositories.dynamodb import (
    DynamoAssignmentRepository,
    DynamoExchangeRepository,
    DynamoGiftProgressRepository,
    DynamoParticipantRepository,
    DynamoPendingRecoveryRepository,
    DynamoRestrictionRepository,
    DynamoUserRepository,
    DynamoWishlistRepository,
    create_tables,
    proposal_id_for_attempt,
    tables_from_resource,
)
from security import EnvelopeCipher

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
TODAY = date(2026, 12, 25)
EX1 = "ex-1"


@pytest.fixture
def ddb():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="ap-south-1")
        client = resource.meta.client
        create_tables(client)
        tables = tables_from_resource(resource)
        yield SimpleNamespace(tables=tables, client=client)


@pytest.fixture
def cipher(ddb):
    kms = boto3.client("kms", region_name="ap-south-1")
    key_id = kms.create_key(Description="test key")["KeyMetadata"]["KeyId"]
    return EnvelopeCipher(kms, key_id=key_id)


@pytest.fixture
def repos(ddb, cipher):
    t = ddb.tables
    participants = DynamoParticipantRepository(t.participants)
    return SimpleNamespace(
        users=DynamoUserRepository(t.users),
        exchanges=DynamoExchangeRepository(t.exchanges),
        participants=participants,
        restrictions=DynamoRestrictionRepository(t.restrictions),
        wishlists=DynamoWishlistRepository(t.wishlists, participants),
        assignments=DynamoAssignmentRepository(t.assignments, cipher),
        gifts=DynamoGiftProgressRepository(t.gift_progress),
        proposals=DynamoPendingRecoveryRepository(t.recovery_proposals, cipher),
        cipher=cipher,
    )


def mk_user(uid="u1", email="u1@example.com"):
    return User(uid, email, f"User {uid}", NOW)


def mk_exchange(eid=EX1, organizer="u1", name="Xmas", version=1):
    return Exchange(
        exchange_id=eid,
        organizer_id=organizer,
        name=name,
        budget_amount=50.0,
        currency="USD",
        exchange_date=TODAY,
        status=ExchangeStatus.OPEN,
        version=version,
        created_at=NOW,
        active_generation=2,
    )


def mk_participant(pid, exchange_id=EX1, status=ParticipantStatus.JOINED):
    return Participant(pid, exchange_id, f"user-{pid}", status, NOW)


def mk_assignment(g, r, exchange_id=EX1, generation=1):
    return Assignment(exchange_id, g, r, generation, NOW)


def mk_wishlist(pid, exchange_id=EX1):
    return Wishlist(
        wishlist_id=f"wl-{pid}",
        participant_id=pid,
        items=[WishlistItem("i1", "Scarf", estimated_price=19.99)],
        updated_at=NOW,
    )


def mk_gift(giver, exchange_id=EX1):
    return GiftProgress(
        exchange_id,
        giver,
        GiftStatus.PLANNING,
        transferability=GiftTransferability.YES,
        compatible_categories=["books"],
    )


def mk_proposal(exchange_id=EX1, attempt=1, **overrides):
    kwargs = dict(
        exchange_id=exchange_id,
        proposal_id=proposal_id_for_attempt(attempt),
        attempt=attempt,
        status=RecoveryProposalStatus.PENDING,
        dropped_participant_id="p3",
        base_version=3,
        base_generation=1,
        roster_signature=((("p1", "joined"), ("p2", "joined")), (), ()),
        plan_generation=2,
        assignments=(
            mk_assignment("p1", "p2", generation=2),
            mk_assignment("p2", "p1", generation=2),
        ),
        changed_count=2,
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
            changed_count=2,
            gift_issues=[],
            privacy_exceptions=[],
            requires_organizer_approval=True,
        ),
        created_at=NOW,
    )
    kwargs.update(overrides)
    return RecoveryProposal(**kwargs)


# --- users ---------------------------------------------------------------


def test_user_roundtrip(repos):
    repos.users.add(mk_user())
    user = repos.users.get("u1")
    assert user.user_id == "u1"
    assert user.email == "u1@example.com"
    assert user.created_at == NOW
    assert repos.users.exists("u1")
    assert not repos.users.exists("nope")


def test_user_duplicate_and_missing(repos):
    repos.users.add(mk_user())
    with pytest.raises(DuplicateError):
        repos.users.add(mk_user())
    with pytest.raises(NotFoundError):
        repos.users.get("missing")


# --- exchanges -----------------------------------------------------------


def test_exchange_roundtrip_and_cas(repos):
    repos.exchanges.add(mk_exchange())
    ex = repos.exchanges.get(EX1)
    assert ex.organizer_id == "u1"
    assert ex.active_generation == 2
    assert ex.budget_amount == 50.0
    assert ex.exchange_date == TODAY

    updated = replace(ex, version=2, status=ExchangeStatus.CLOSED)
    repos.exchanges.update(updated, expected_version=1)
    assert repos.exchanges.get(EX1).version == 2

    stale = replace(repos.exchanges.get(EX1), version=5)
    with pytest.raises(VersionConflictError):
        repos.exchanges.update(stale, expected_version=1)
    # Failed CAS must not have written.
    assert repos.exchanges.get(EX1).version == 2


def test_exchange_duplicate_missing_list(repos):
    repos.exchanges.add(mk_exchange())
    repos.exchanges.add(mk_exchange(eid="ex-2", organizer="u2"))
    with pytest.raises(DuplicateError):
        repos.exchanges.add(mk_exchange())
    with pytest.raises(NotFoundError):
        repos.exchanges.get("missing")
    with pytest.raises(NotFoundError):
        repos.exchanges.update(mk_exchange(eid="ghost"))
    mine = repos.exchanges.list_by_organizer("u1")
    assert [e.exchange_id for e in mine] == [EX1]


# --- participants --------------------------------------------------------


def test_participant_lifecycle(repos):
    repos.participants.add(mk_participant("p1"))
    repos.participants.add(mk_participant("p2"))
    assert len(repos.participants.list_by_exchange(EX1)) == 2
    assert repos.participants.get(EX1, "p1").participation_status is (
        ParticipantStatus.JOINED
    )

    updated = repos.participants.update_status(
        EX1, "p1", ParticipantStatus.DROPPED_OUT
    )
    assert updated.participation_status is ParticipantStatus.DROPPED_OUT
    assert repos.participants.get(EX1, "p1").participation_status is (
        ParticipantStatus.DROPPED_OUT
    )


def test_participant_duplicate_missing_and_isolation(repos):
    repos.participants.add(mk_participant("p1"))
    # Same participant_id in a different exchange is a distinct record.
    repos.participants.add(mk_participant("p1", exchange_id="ex-2"))
    with pytest.raises(DuplicateError):
        repos.participants.add(mk_participant("p1"))
    with pytest.raises(NotFoundError):
        repos.participants.get(EX1, "ghost")
    with pytest.raises(NotFoundError):
        repos.participants.get("ex-2", "p2")
    with pytest.raises(NotFoundError):
        repos.participants.update_status(
            EX1, "ghost", ParticipantStatus.REMOVED
        )


# --- restrictions --------------------------------------------------------


def test_restriction_directed_dedupe(repos):
    repos.restrictions.add(Restriction(EX1, "p1", "p2"))
    repos.restrictions.add(Restriction(EX1, "p2", "p1"))  # reverse allowed
    with pytest.raises(DuplicateError):
        repos.restrictions.add(Restriction(EX1, "p1", "p2"))
    listed = repos.restrictions.list_by_exchange(EX1)
    assert {(r.giver_id, r.recipient_id) for r in listed} == {
        ("p1", "p2"),
        ("p2", "p1"),
    }


def test_restriction_delete(repos):
    repos.restrictions.add(Restriction(EX1, "p1", "p2"))
    repos.restrictions.add(Restriction(EX1, "p2", "p1"))
    repos.restrictions.delete(EX1, "p1", "p2")
    listed = repos.restrictions.list_by_exchange(EX1)
    assert [(r.giver_id, r.recipient_id) for r in listed] == [("p2", "p1")]
    with pytest.raises(NotFoundError):
        repos.restrictions.delete(EX1, "p1", "p2")
    with pytest.raises(NotFoundError):
        repos.restrictions.delete(EX1, "p1", "p9")


# --- wishlists -----------------------------------------------------------


def test_wishlist_requires_participant(repos):
    repos.participants.add(mk_participant("p1"))
    with pytest.raises(NotFoundError):
        repos.wishlists.save(mk_wishlist("p9"), EX1)
    repos.wishlists.save(mk_wishlist("p1"), EX1)
    wl = repos.wishlists.get_for_participant(EX1, "p1")
    assert wl.participant_id == "p1"
    assert wl.items[0].estimated_price == 19.99
    # Wrong exchange is invisible.
    with pytest.raises(NotFoundError):
        repos.wishlists.get_for_participant("ex-2", "p1")


def test_wishlist_update_delete_list(repos):
    repos.participants.add(mk_participant("p1"))
    repos.wishlists.save(mk_wishlist("p1"), EX1)
    repos.wishlists.save(mk_wishlist("p1"), EX1)  # upsert
    assert len(repos.wishlists.list_by_exchange(EX1)) == 1
    repos.wishlists.delete(EX1, "p1")
    with pytest.raises(NotFoundError):
        repos.wishlists.get_for_participant(EX1, "p1")
    with pytest.raises(NotFoundError):
        repos.wishlists.delete(EX1, "p1")


# --- gift progress -------------------------------------------------------


def test_gift_progress_roundtrip(repos):
    repos.gifts.save(mk_gift("p1"))
    gift = repos.gifts.get(EX1, "p1")
    assert gift.status is GiftStatus.PLANNING
    assert gift.transferability is GiftTransferability.YES
    assert gift.compatible_categories == ["books"]
    repos.gifts.save(replace(gift, status=GiftStatus.PURCHASED))
    assert repos.gifts.get(EX1, "p1").status is GiftStatus.PURCHASED
    with pytest.raises(NotFoundError):
        repos.gifts.get(EX1, "ghost")
    assert len(repos.gifts.list_by_exchange(EX1)) == 1


# --- assignments ---------------------------------------------------------


def _cycle(generation=1, exchange_id=EX1):
    """Valid 3-participant bijection: p1->p2->p3->p1."""
    return [
        mk_assignment("p1", "p2", exchange_id=exchange_id, generation=generation),
        mk_assignment("p2", "p3", exchange_id=exchange_id, generation=generation),
        mk_assignment("p3", "p1", exchange_id=exchange_id, generation=generation),
    ]


def test_assignment_generation_roundtrip(repos):
    repos.assignments.replace_generation(EX1, 1, _cycle())
    gen = repos.assignments.get_generation(EX1, 1)
    assert len(gen) == 3
    assert repos.assignments.get_for_giver(EX1, 1, "p2").recipient_id == "p3"
    assert repos.assignments.get_for_giver(EX1, 1, "ghost") is None
    assert repos.assignments.list_generations(EX1) == (1,)


def test_assignment_recipient_lookup_consistent_query(repos):
    repos.assignments.replace_generation(EX1, 1, _cycle())
    repos.assignments.replace_generation(EX1, 2, _cycle(generation=2))
    hit = repos.assignments.get_for_recipient(EX1, 2, "p3")
    assert hit is not None and hit.giver_id == "p2"
    # Generation scoping: gen-1 lookup still resolves independently.
    assert repos.assignments.get_for_recipient(EX1, 1, "p3").giver_id == "p2"
    assert repos.assignments.get_for_recipient(EX1, 2, "ghost") is None
    assert repos.assignments.list_generations(EX1) == (1, 2)


def test_assignment_generation_validation(repos):
    with pytest.raises(ConsistencyError):
        repos.assignments.replace_generation(EX1, 1, [])
    with pytest.raises(ConsistencyError):
        # Not a bijection: p1 appears as giver twice.
        repos.assignments.replace_generation(
            EX1,
            1,
            [
                mk_assignment("p1", "p2"),
                mk_assignment("p1", "p3"),
                mk_assignment("p3", "p1"),
            ],
        )
    with pytest.raises(ValueError):
        repos.assignments.replace_generation(EX1, 0, _cycle())
    with pytest.raises(NotFoundError):
        repos.assignments.get_generation(EX1, 99)


def test_assignment_replace_is_atomic(repos):
    repos.assignments.replace_generation(EX1, 1, _cycle())
    # Replacing with an invalid set must leave the old generation intact.
    with pytest.raises(ConsistencyError):
        repos.assignments.replace_generation(EX1, 1, [mk_assignment("p1", "p2")])
    assert len(repos.assignments.get_generation(EX1, 1)) == 3


# --- recovery proposals ---------------------------------------------------


def test_proposal_lifecycle_and_history(repos):
    assert repos.proposals.next_attempt(EX1) == 1
    p1 = mk_proposal(attempt=1)
    repos.proposals.create(p1, expected_attempt=1)
    assert repos.proposals.next_attempt(EX1) == 2

    pending = repos.proposals.get_pending(EX1)
    assert pending.proposal_id == "r0001"
    assert pending.status is RecoveryProposalStatus.PENDING
    # Signature and assignments survive the round-trip.
    assert pending.roster_signature == p1.roster_signature
    assert pending.assignments == p1.assignments
    assert pending.result.status is RecoveryStatus.REQUIRES_APPROVAL

    updated = repos.proposals.transition_status(
        EX1, "r0001", RecoveryProposalStatus.REJECTED
    )
    assert updated.status is RecoveryProposalStatus.REJECTED
    assert updated.resolved_at is not None
    with pytest.raises(NotFoundError):
        repos.proposals.get_pending(EX1)

    # History retains the terminal record.
    history = repos.proposals.list_history(EX1)
    assert [p.proposal_id for p in history] == ["r0001"]

    # A second proposal can now be created at attempt 2.
    p2 = mk_proposal(attempt=2)
    repos.proposals.create(p2, expected_attempt=2)
    assert repos.proposals.get_pending(EX1).proposal_id == "r0002"
    assert [p.attempt for p in repos.proposals.list_history(EX1)] == [1, 2]


def test_proposal_create_invariants(repos):
    p1 = mk_proposal(attempt=1)
    repos.proposals.create(p1, expected_attempt=1)

    # Second pending proposal for the same exchange is rejected.
    p2 = mk_proposal(attempt=2)
    with pytest.raises(ConsistencyError):
        repos.proposals.create(p2, expected_attempt=2)

    # Stale expected_attempt is rejected on a fresh exchange: the next
    # attempt there is 1, not 2.
    with pytest.raises(ConsistencyError):
        repos.proposals.create(
            mk_proposal(exchange_id="ex-9", attempt=2),
            expected_attempt=2,
        )

    # Duplicate proposal identity is rejected.
    with pytest.raises((ConsistencyError, DuplicateError)):
        repos.proposals.create(
            mk_proposal(attempt=1), expected_attempt=1
        )


def test_proposal_concurrent_creation_rejected(ddb, repos):
    """A second repository instance (simulating another Lambda) cannot
    claim the pending slot."""
    other = DynamoPendingRecoveryRepository(
        ddb.tables.recovery_proposals, repos.cipher
    )
    repos.proposals.create(mk_proposal(attempt=1), expected_attempt=1)
    with pytest.raises(ConsistencyError):
        other.create(mk_proposal(attempt=2), expected_attempt=2)
    # And it sees the same pending proposal.
    assert other.get_pending(EX1).proposal_id == "r0001"


def test_proposal_transition_guards(repos):
    repos.proposals.create(mk_proposal(attempt=1), expected_attempt=1)
    # Wrong expected status.
    with pytest.raises(ConsistencyError):
        repos.proposals.transition_status(
            EX1, "r0001", RecoveryProposalStatus.STALE,
            expected_status=RecoveryProposalStatus.REJECTED,
        )
    # Unknown proposal.
    with pytest.raises(NotFoundError):
        repos.proposals.transition_status(
            EX1, "r9999", RecoveryProposalStatus.REJECTED
        )
    # Terminal transition cannot be repeated.
    repos.proposals.transition_status(
        EX1, "r0001", RecoveryProposalStatus.ACTIVATED
    )
    with pytest.raises(ConsistencyError):
        repos.proposals.transition_status(
            EX1, "r0001", RecoveryProposalStatus.REJECTED
        )


def test_proposal_persistence_across_instances(ddb, repos):
    repos.proposals.create(mk_proposal(attempt=1), expected_attempt=1)
    # Brand-new repository instance over the same table sees the state.
    reloaded = DynamoPendingRecoveryRepository(
        ddb.tables.recovery_proposals, repos.cipher
    )
    assert reloaded.get_pending(EX1).proposal_id == "r0001"
    assert reloaded.next_attempt(EX1) == 2


def test_proposal_history_multiple_attempts(repos):
    for attempt in (1, 2, 3):
        repos.proposals.create(
            mk_proposal(attempt=attempt), expected_attempt=attempt
        )
        repos.proposals.transition_status(
            EX1,
            proposal_id_for_attempt(attempt),
            RecoveryProposalStatus.REJECTED,
        )
    history = repos.proposals.list_history(EX1)
    assert [p.proposal_id for p in history] == ["r0001", "r0002", "r0003"]
    assert all(
        p.status is RecoveryProposalStatus.REJECTED for p in history
    )
    assert repos.proposals.next_attempt(EX1) == 4


# --- in-memory proposal repository parity ---------------------------------


def test_inmemory_proposals_parity():
    repo = InMemoryPendingRecoveryRepository()
    assert repo.next_attempt(EX1) == 1
    repo.create(mk_proposal(attempt=1), expected_attempt=1)
    assert repo.get_pending(EX1).proposal_id == "r0001"
    with pytest.raises(ConsistencyError):
        repo.create(mk_proposal(attempt=2), expected_attempt=2)
    repo.transition_status(EX1, "r0001", RecoveryProposalStatus.STALE)
    with pytest.raises(NotFoundError):
        repo.get_pending(EX1)
    repo.create(mk_proposal(attempt=2), expected_attempt=2)
    assert [p.attempt for p in repo.list_history(EX1)] == [1, 2]


def test_participant_list_by_user_gsi(repos):
    """UserIdIndex returns a user's participant records across exchanges
    without scanning — the joined-exchanges lookup path."""
    from dataclasses import replace

    repos.participants.add(replace(mk_participant("p1"), user_id="alice"))
    repos.participants.add(replace(mk_participant("p2"), user_id="alice"))
    repos.participants.add(
        replace(mk_participant("p3", exchange_id="ex-2"), user_id="alice")
    )
    repos.participants.add(replace(mk_participant("p4"), user_id="bob"))
    mine = repos.participants.list_by_user("alice")
    assert {p.participant_id for p in mine} == {"p1", "p2", "p3"}
    assert {p.exchange_id for p in mine} == {EX1, "ex-2"}
    assert repos.participants.list_by_user("bob")[0].participant_id == "p4"
    assert repos.participants.list_by_user("nobody") == ()

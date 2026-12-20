"""Tests for repository interfaces and in-memory implementations (Phase 5A)."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from models import (
    Assignment,
    Exchange,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    GiftTransferability,
    Participant,
    ParticipantStatus,
    Restriction,
    User,
    Wishlist,
    WishlistItem,
)
from repositories import (
    ConsistencyError,
    DuplicateError,
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryParticipantRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
    NotFoundError,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
TODAY = date(2026, 12, 25)
EX1 = "ex-1"
EX2 = "ex-2"


def mk_user(uid="u1", email="u1@example.com"):
    return User(uid, email, f"User {uid}", NOW)


def mk_exchange(eid=EX1, organizer="u1", name="Xmas"):
    return Exchange(
        exchange_id=eid,
        organizer_id=organizer,
        name=name,
        budget_amount=50.0,
        currency="USD",
        exchange_date=TODAY,
        status=ExchangeStatus.OPEN,
        version=1,
        created_at=NOW,
    )


def mk_participant(pid, exchange_id=EX1, status=ParticipantStatus.JOINED):
    return Participant(pid, exchange_id, f"user-{pid}", status, NOW)


def mk_assignment(g, r, exchange_id=EX1, generation=1):
    return Assignment(exchange_id, g, r, generation, NOW)


def mk_wishlist(pid, exchange_id=EX1, items=None):
    return Wishlist(
        wishlist_id=f"wl-{pid}",
        participant_id=pid,
        items=items if items is not None else [WishlistItem("i1", "Scarf")],
        updated_at=NOW,
    )


def mk_gift(giver, exchange_id=EX1):
    return GiftProgress(exchange_id, giver, GiftStatus.PLANNING)


# --- users ---------------------------------------------------------------


def test_user_add_get_exists():
    repo = InMemoryUserRepository()
    user = mk_user()
    repo.add(user)
    assert repo.get("u1") == user
    assert repo.exists("u1") is True
    assert repo.exists("nope") is False


def test_user_duplicate_rejected():
    repo = InMemoryUserRepository()
    repo.add(mk_user())
    with pytest.raises(DuplicateError):
        repo.add(mk_user())


def test_user_unknown_raises_not_found():
    repo = InMemoryUserRepository()
    with pytest.raises(NotFoundError):
        repo.get("ghost")


# --- exchanges -------------------------------------------------------------


def test_exchange_add_get_update_list_by_organizer():
    repo = InMemoryExchangeRepository()
    repo.add(mk_exchange())
    repo.add(mk_exchange(eid=EX2, organizer="u2"))
    assert repo.get(EX1).name == "Xmas"

    updated = replace(repo.get(EX1), name="Holiday", version=2)
    repo.update(updated)
    assert repo.get(EX1).name == "Holiday"
    assert repo.get(EX1).version == 2

    assert {e.exchange_id for e in repo.list_by_organizer("u1")} == {EX1}
    assert repo.list_by_organizer("nobody") == ()


def test_exchange_duplicate_and_unknown():
    repo = InMemoryExchangeRepository()
    repo.add(mk_exchange())
    with pytest.raises(DuplicateError):
        repo.add(mk_exchange())
    with pytest.raises(NotFoundError):
        repo.update(mk_exchange(eid="ghost"))
    with pytest.raises(NotFoundError):
        repo.get("ghost")


# --- participants ----------------------------------------------------------


def test_participant_add_get_list_scoped():
    repo = InMemoryParticipantRepository()
    repo.add(mk_participant("a"))
    repo.add(mk_participant("b"))
    repo.add(mk_participant("a", exchange_id=EX2))  # same id, other exchange
    assert repo.get(EX1, "a").exchange_id == EX1
    assert repo.get(EX2, "a").exchange_id == EX2
    assert {p.participant_id for p in repo.list_by_exchange(EX1)} == {"a", "b"}
    assert {p.participant_id for p in repo.list_by_exchange(EX2)} == {"a"}


def test_participant_duplicate_and_unknown():
    repo = InMemoryParticipantRepository()
    repo.add(mk_participant("a"))
    with pytest.raises(DuplicateError):
        repo.add(mk_participant("a"))  # same exchange+id
    repo.add(mk_participant("a", exchange_id=EX2))  # different exchange: OK
    with pytest.raises(NotFoundError):
        repo.get(EX1, "ghost")
    with pytest.raises(NotFoundError):
        repo.get(EX2, "b")  # 'b' only exists in EX1 — isolation


def test_participant_update_status():
    repo = InMemoryParticipantRepository()
    repo.add(mk_participant("a"))
    updated = repo.update_status(EX1, "a", ParticipantStatus.DROPPED_OUT)
    assert updated.participation_status is ParticipantStatus.DROPPED_OUT
    assert repo.get(EX1, "a").participation_status is ParticipantStatus.DROPPED_OUT
    with pytest.raises(NotFoundError):
        repo.update_status(EX1, "ghost", ParticipantStatus.REMOVED)


# --- restrictions ----------------------------------------------------------


def test_restriction_add_list_directed():
    repo = InMemoryRestrictionRepository()
    repo.add(Restriction(EX1, "a", "b"))
    repo.add(Restriction(EX1, "b", "a"))  # reverse direction is distinct
    repo.add(Restriction(EX2, "a", "b"))  # same pair, other exchange
    ex1 = repo.list_by_exchange(EX1)
    assert {(r.giver_id, r.recipient_id) for r in ex1} == {("a", "b"), ("b", "a")}
    assert len(repo.list_by_exchange(EX2)) == 1


def test_restriction_duplicate_rejected():
    repo = InMemoryRestrictionRepository()
    repo.add(Restriction(EX1, "a", "b"))
    with pytest.raises(DuplicateError):
        repo.add(Restriction(EX1, "a", "b"))


def test_restriction_delete():
    repo = InMemoryRestrictionRepository()
    repo.add(Restriction(EX1, "a", "b"))
    repo.add(Restriction(EX1, "b", "a"))  # reverse direction survives
    repo.add(Restriction(EX2, "a", "b"))  # other exchange untouched
    repo.delete(EX1, "a", "b")
    assert {(r.giver_id, r.recipient_id) for r in repo.list_by_exchange(EX1)} == {
        ("b", "a")
    }
    assert len(repo.list_by_exchange(EX2)) == 1
    with pytest.raises(NotFoundError):
        repo.delete(EX1, "a", "b")
    with pytest.raises(NotFoundError):
        repo.delete(EX2, "a", "c")


# --- wishlists ---------------------------------------------------------------


def _wishlist_repo():
    participants = InMemoryParticipantRepository()
    participants.add(mk_participant("a"))
    participants.add(mk_participant("b", exchange_id=EX2))
    return participants, InMemoryWishlistRepository(participants)


def test_wishlist_save_get_scoped():
    participants, repo = _wishlist_repo()
    repo.save(mk_wishlist("a"), EX1)
    repo.save(mk_wishlist("b"), EX2)
    assert repo.get_for_participant(EX1, "a").participant_id == "a"
    assert {w.participant_id for w in repo.list_by_exchange(EX1)} == {"a"}
    assert {w.participant_id for w in repo.list_by_exchange(EX2)} == {"b"}


def test_wishlist_upsert_and_unknown_participant():
    participants, repo = _wishlist_repo()
    repo.save(mk_wishlist("a"), EX1)
    updated = Wishlist("wl-a", "a", [WishlistItem("i2", "Mug")], NOW)
    repo.save(updated, EX1)  # same participant -> replace
    assert [i.item_id for i in repo.get_for_participant(EX1, "a").items] == ["i2"]
    with pytest.raises(NotFoundError):
        repo.save(mk_wishlist("ghost"), EX1)
    with pytest.raises(NotFoundError):
        repo.get_for_participant(EX1, "ghost")


def test_wishlist_wrong_exchange_rejected():
    participants, repo = _wishlist_repo()
    # 'b' exists only in EX2 — saving under EX1 must fail
    with pytest.raises(NotFoundError):
        repo.save(mk_wishlist("b"), EX1)


def test_wishlist_defensive_copy():
    participants, repo = _wishlist_repo()
    repo.save(mk_wishlist("a"), EX1)
    fetched = repo.get_for_participant(EX1, "a")
    fetched.items.append(WishlistItem("evil", "Injected"))
    assert len(repo.get_for_participant(EX1, "a").items) == 1


# --- assignments -------------------------------------------------------------


def _gen1():
    # bijection over {a,b,c}
    return [mk_assignment("a", "b"), mk_assignment("b", "c"), mk_assignment("c", "a")]


def test_assignment_store_and_get_generation():
    repo = InMemoryAssignmentRepository()
    repo.replace_generation(EX1, 1, _gen1())
    got = repo.get_generation(EX1, 1)
    assert {a.giver_id: a.recipient_id for a in got} == {
        "a": "b", "b": "c", "c": "a",
    }
    assert all(a.generation == 1 and a.exchange_id == EX1 for a in got)
    with pytest.raises(NotFoundError):
        repo.get_generation(EX1, 2)
    with pytest.raises(NotFoundError):
        repo.get_generation(EX2, 1)  # exchange isolation


def test_assignment_narrow_lookups():
    repo = InMemoryAssignmentRepository()
    repo.replace_generation(EX1, 1, _gen1())
    assert repo.get_for_giver(EX1, 1, "a").recipient_id == "b"
    assert repo.get_for_recipient(EX1, 1, "a").giver_id == "c"
    assert repo.get_for_giver(EX1, 1, "ghost") is None
    assert repo.get_for_recipient(EX1, 1, "ghost") is None


def test_assignment_rejects_partial_set():
    repo = InMemoryAssignmentRepository()
    repo.replace_generation(EX1, 1, _gen1())
    partial = _gen1()[:2]  # missing one giver/recipient
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 2, partial)
    # previous generations untouched
    assert len(repo.get_generation(EX1, 1)) == 3
    with pytest.raises(NotFoundError):
        repo.get_generation(EX1, 2)


def test_assignment_rejects_duplicate_giver_and_recipient():
    repo = InMemoryAssignmentRepository()
    dup_giver = [mk_assignment("a", "b"), mk_assignment("a", "c"), mk_assignment("c", "a")]
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 1, dup_giver)
    with pytest.raises(ValueError):
        mk_assignment("b", "b")  # self-assignment rejected by the model
    dup_recipient = [mk_assignment("a", "b"), mk_assignment("b", "c"), mk_assignment("c", "b")]
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 1, dup_recipient)


def test_assignment_rejects_wrong_exchange_and_generation():
    repo = InMemoryAssignmentRepository()
    mixed = _gen1() + [mk_assignment("x", "y", exchange_id=EX2)]
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 1, mixed)
    wrong_gen = [mk_assignment("a", "b", generation=2),
                 mk_assignment("b", "c", generation=2),
                 mk_assignment("c", "a", generation=2)]
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 1, wrong_gen)


def test_assignment_atomic_replace_preserves_previous():
    """A failed replacement must not partially overwrite stored state."""
    repo = InMemoryAssignmentRepository()
    repo.replace_generation(EX1, 1, _gen1())
    repo.replace_generation(EX1, 2, [
        mk_assignment("a", "c", generation=2),
        mk_assignment("b", "a", generation=2),
        mk_assignment("c", "b", generation=2),
    ])
    # Failed replacement of generation 2 (partial set)
    with pytest.raises(ConsistencyError):
        repo.replace_generation(EX1, 2, _gen1()[:2])
    # Generation 2 is still the ORIGINAL complete gen-2 mapping
    gen2 = {a.giver_id: a.recipient_id for a in repo.get_generation(EX1, 2)}
    assert gen2 == {"a": "c", "b": "a", "c": "b"}
    # Generation 1 untouched too
    assert len(repo.get_generation(EX1, 1)) == 3


def test_assignment_generations_coexist():
    repo = InMemoryAssignmentRepository()
    repo.replace_generation(EX1, 1, _gen1())
    repo.replace_generation(EX1, 2, [
        mk_assignment("a", "c", generation=2),
        mk_assignment("b", "a", generation=2),
        mk_assignment("c", "b", generation=2),
    ])
    assert repo.get_for_giver(EX1, 1, "a").recipient_id == "b"
    assert repo.get_for_giver(EX1, 2, "a").recipient_id == "c"


# --- gift progress ------------------------------------------------------------


def test_gift_save_get_list():
    repo = InMemoryGiftProgressRepository()
    repo.save(mk_gift("a"))
    repo.save(mk_gift("b"))
    repo.save(mk_gift("a", exchange_id=EX2))
    assert repo.get(EX1, "a").status is GiftStatus.PLANNING
    assert {g.giver_id for g in repo.list_by_exchange(EX1)} == {"a", "b"}
    assert {g.giver_id for g in repo.list_by_exchange(EX2)} == {"a"}
    with pytest.raises(NotFoundError):
        repo.get(EX1, "ghost")


def test_gift_upsert():
    repo = InMemoryGiftProgressRepository()
    repo.save(mk_gift("a"))
    repo.save(GiftProgress(EX1, "a", GiftStatus.PURCHASED,
                           GiftTransferability.YES, personalized=False))
    got = repo.get(EX1, "a")
    assert got.status is GiftStatus.PURCHASED
    assert got.personalized is False


def test_gift_defensive_copy():
    repo = InMemoryGiftProgressRepository()
    repo.save(GiftProgress(EX1, "a", GiftStatus.PURCHASED,
                           compatible_categories=["books"]))
    fetched = repo.get(EX1, "a")
    fetched.compatible_categories.append("evil")
    assert repo.get(EX1, "a").compatible_categories == ["books"]


# --- isolation -----------------------------------------------------------------


def test_repository_instances_are_isolated():
    r1 = InMemoryUserRepository()
    r2 = InMemoryUserRepository()
    r1.add(mk_user())
    assert r2.exists("u1") is False
    with pytest.raises(NotFoundError):
        r2.get("u1")

    a1 = InMemoryAssignmentRepository()
    a2 = InMemoryAssignmentRepository()
    a1.replace_generation(EX1, 1, _gen1())
    with pytest.raises(NotFoundError):
        a2.get_generation(EX1, 1)

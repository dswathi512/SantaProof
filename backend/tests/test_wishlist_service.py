"""Tests for WishlistService (Phase 5C)."""

from datetime import UTC, date, datetime

import pytest

from models import (
    ExchangeStatus,
    OrganizerParticipationMode,
    ParticipantStatus,
    User,
    WishlistItem,
)
from repositories import (
    InMemoryExchangeRepository,
    InMemoryParticipantRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
)
from services import (
    ExchangeService,
    InvalidWishlistError,
    ParticipantService,
    UnauthorizedError,
    WishlistNotFoundError,
    WishlistService,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
FUTURE = date(2026, 12, 25)


def item(iid="i1", title="Gift"):
    return WishlistItem(item_id=iid, title=title)


@pytest.fixture
def env():
    users = InMemoryUserRepository()
    exchanges = InMemoryExchangeRepository()
    participants = InMemoryParticipantRepository()
    restrictions = InMemoryRestrictionRepository()
    wishlists = InMemoryWishlistRepository(participants)
    for uid in ("org", "alice", "bob", "carol"):
        users.add(User(uid, f"{uid}@example.com", uid.title(), NOW))
    exchange_service = ExchangeService(
        users=users, exchanges=exchanges, participants=participants
    )
    participant_service = ParticipantService(
        users=users,
        exchanges=exchanges,
        participants=participants,
        restrictions=restrictions,
    )
    wishlist_service = WishlistService(
        exchanges=exchanges, participants=participants, wishlists=wishlists
    )
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "wishlists": wishlists,
        "exchange_service": exchange_service,
        "participant_service": participant_service,
        "wishlist_service": wishlist_service,
    }


def make_exchange(env, mode=OrganizerParticipationMode.ORGANIZER_ONLY,
                  exchange_id="ex-1"):
    return env["exchange_service"].create_exchange(
        organizer_id="org", name="Xmas", budget_amount=50.0, currency="USD",
        exchange_date=FUTURE, organizer_mode=mode,
        exchange_id=exchange_id, created_at=NOW,
    )


def open_exchange(env, **kw):
    ex = make_exchange(env, **kw)
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    return ex


def joined(env, ex, user="alice"):
    return env["participant_service"].join_exchange(
        ex.exchange_id, user_id=user
    )


# --- create / read / update -----------------------------------------------------


def test_create_and_get_own_wishlist(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    wl = svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item("i1", "Book")]
    )
    assert wl.participant_id
    got = svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert got is not None
    assert [i.item_id for i in got.items] == ["i1"]


def test_get_returns_none_when_no_wishlist(env):
    ex = open_exchange(env)
    joined(env, ex)
    assert env["wishlist_service"].get_my_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ) is None


def test_update_replaces_items_and_preserves_id(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    first = svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item("i1")]
    )
    second = svc.create_or_update_wishlist(
        ex.exchange_id,
        actor_user_id="alice",
        items=[item("i2", "Mug"), item("i3", "Scarf")],
    )
    assert second.wishlist_id == first.wishlist_id
    got = svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert [i.item_id for i in got.items] == ["i2", "i3"]


def test_dict_items_accepted(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    wl = svc.create_or_update_wishlist(
        ex.exchange_id,
        actor_user_id="alice",
        items=[{"item_id": "i1", "title": "Kettle", "estimated_price": 30.0}],
    )
    assert wl.items[0].title == "Kettle"


# --- privacy --------------------------------------------------------------------


def test_participant_cannot_read_or_overwrite_anothers(env):
    ex = open_exchange(env)
    joined(env, ex, "alice")
    joined(env, ex, "bob")
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item("secret")]
    )
    # bob sees only his own (none) — alice's wishlist is invisible
    assert svc.get_my_wishlist(ex.exchange_id, actor_user_id="bob") is None
    # bob's write cannot touch alice's record
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="bob", items=[item("b1")]
    )
    alice_wl = svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert [i.item_id for i in alice_wl.items] == ["secret"]


def test_no_method_accepts_target_participant(env):
    # Structural privacy: the public API has no participant_id parameter
    # for reads/writes — only the actor's own record is reachable.
    import inspect

    for name in ("get_my_wishlist", "create_or_update_wishlist",
                 "delete_my_wishlist"):
        params = inspect.signature(
            env["wishlist_service"].__class__.__dict__[name]
        ).parameters
        assert "participant_id" not in params


def test_returned_wishlist_is_defensive_copy(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item("i1")]
    )
    got = svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    got.items.clear()
    again = svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert len(again.items) == 1


# --- organizer modes -------------------------------------------------------------


def test_organizer_only_cannot_use_wishlist(env):
    ex = open_exchange(env)  # ORGANIZER_ONLY
    joined(env, ex, "alice")
    svc = env["wishlist_service"]
    with pytest.raises(UnauthorizedError):
        svc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="org", items=[item()]
        )
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex.exchange_id, actor_user_id="org")
    with pytest.raises(UnauthorizedError):
        svc.delete_my_wishlist(ex.exchange_id, actor_user_id="org")


def test_organizer_player_uses_own_wishlist(env):
    ex = open_exchange(
        env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    )
    svc = env["wishlist_service"]
    wl = svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="org", items=[item("org-gift")]
    )
    assert wl is not None
    assert svc.get_my_wishlist(
        ex.exchange_id, actor_user_id="org"
    ).items[0].item_id == "org-gift"


def test_outsider_denied(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    with pytest.raises(UnauthorizedError):
        svc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="carol", items=[item()]
        )
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex.exchange_id, actor_user_id="carol")


def test_dropped_and_removed_denied(env):
    ex = open_exchange(env)
    p = joined(env, ex)
    svc = env["wishlist_service"]
    psvc = env["participant_service"]
    psvc.leave_exchange(ex.exchange_id, p.participant_id,
                        actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="alice", items=[item()]
        )

    ex2 = open_exchange(env, exchange_id="ex-2")
    p2 = joined(env, ex2, "bob")
    psvc.update_status(
        ex2.exchange_id, p2.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex2.exchange_id, actor_user_id="bob")


# --- lifecycle -------------------------------------------------------------------


def test_draft_allows_organizer_player_wishlist(env):
    # DRAFT: participants created at exchange creation (organizer-player)
    # may prepare wishlists; regular joins are still impossible pre-OPEN.
    ex = make_exchange(
        env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    )
    svc = env["wishlist_service"]
    wl = svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="org", items=[item("draft")]
    )
    assert wl.items[0].item_id == "draft"
    assert svc.get_my_wishlist(
        ex.exchange_id, actor_user_id="org"
    ).items[0].item_id == "draft"


def test_open_allows_edits(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item()]
    )
    assert svc.get_my_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ) is not None


def _transition(env, ex, *targets):
    for t in targets:
        env["exchange_service"].transition_status(
            ex.exchange_id, actor_user_id="org", target=t
        )


def test_closed_denies_edits_but_allows_reads(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item("i1")]
    )
    _transition(env, ex, ExchangeStatus.CLOSED)
    assert svc.get_my_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ).items[0].item_id == "i1"
    with pytest.raises(UnauthorizedError):
        svc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="alice", items=[item("i2")]
        )
    with pytest.raises(UnauthorizedError):
        svc.delete_my_wishlist(ex.exchange_id, actor_user_id="alice")


def test_completed_and_cancelled_deny_everything(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item()]
    )
    _transition(env, ex, ExchangeStatus.CLOSED, ExchangeStatus.COMPLETED)
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="alice", items=[item()]
        )

    ex2 = open_exchange(env, exchange_id="ex-c")
    joined(env, ex2)
    _transition(env, ex2, ExchangeStatus.CANCELLED)
    with pytest.raises(UnauthorizedError):
        svc.get_my_wishlist(ex2.exchange_id, actor_user_id="alice")


# --- validation ------------------------------------------------------------------


def test_duplicate_item_ids_rejected(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    with pytest.raises(InvalidWishlistError):
        svc.create_or_update_wishlist(
            ex.exchange_id,
            actor_user_id="alice",
            items=[item("dup"), item("dup", "Other")],
        )
    # nothing was stored
    assert svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice") is None


def test_malformed_items_rejected_without_leaking_contents(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    with pytest.raises(InvalidWishlistError) as excinfo:
        svc.create_or_update_wishlist(
            ex.exchange_id,
            actor_user_id="alice",
            items=[{"item_id": "i1"}],  # missing required title
        )
    assert "i1" not in str(excinfo.value)


def test_scoping_across_exchanges(env):
    ex1 = open_exchange(env, exchange_id="ex-a")
    ex2 = open_exchange(env, exchange_id="ex-b")
    joined(env, ex1, "alice")
    joined(env, ex2, "alice")
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex1.exchange_id, actor_user_id="alice", items=[item("only-ex1")]
    )
    # same user, different exchange: no wishlist there
    assert svc.get_my_wishlist(ex2.exchange_id, actor_user_id="alice") is None


# --- delete ------------------------------------------------------------------------


def test_delete_own_wishlist(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    svc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice", items=[item()]
    )
    svc.delete_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert svc.get_my_wishlist(ex.exchange_id, actor_user_id="alice") is None


def test_delete_missing_wishlist_raises(env):
    ex = open_exchange(env)
    joined(env, ex)
    svc = env["wishlist_service"]
    with pytest.raises(WishlistNotFoundError):
        svc.delete_my_wishlist(ex.exchange_id, actor_user_id="alice")

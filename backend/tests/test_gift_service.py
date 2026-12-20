"""GiftService tests — ownership, assignment gating, aggregate privacy."""

from datetime import UTC, date, datetime

import pytest

from models import (
    ExchangeStatus,
    GiftStatus,
    GiftTransferability,
    OrganizerParticipationMode,
    User,
)
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryParticipantRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
)
from services import (
    AssignmentService,
    ExchangeService,
    GiftService,
    NoActiveGenerationError,
    ParticipantService,
    UnauthorizedError,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
FUTURE = date(2026, 12, 25)


@pytest.fixture
def env():
    users = InMemoryUserRepository()
    exchanges = InMemoryExchangeRepository()
    participants = InMemoryParticipantRepository()
    restrictions = InMemoryRestrictionRepository()
    wishlists = InMemoryWishlistRepository(participants)
    assignments = InMemoryAssignmentRepository()
    gifts = InMemoryGiftProgressRepository()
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
    assignment_service = AssignmentService(
        exchanges=exchanges,
        participants=participants,
        restrictions=restrictions,
        assignments=assignments,
        wishlists=wishlists,
    )
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "gifts": gifts,
        "exchange_service": exchange_service,
        "participant_service": participant_service,
        "assignment_service": assignment_service,
        "gift_service": GiftService(
            exchanges=exchanges,
            participants=participants,
            assignments=assignment_service,
            gifts=gifts,
        ),
    }


def drawn(env, users=("alice", "bob"), mode=OrganizerParticipationMode.ORGANIZER_ONLY):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=50.0, currency="USD",
        exchange_date=FUTURE, organizer_mode=mode,
        exchange_id="ex-g", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    for u in users:
        env["participant_service"].join_exchange(ex.exchange_id, user_id=u)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    return ex


# --- participant reads/writes -------------------------------------------------


def test_get_my_gift_progress_none_before_draw(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=50.0, currency="USD",
        exchange_date=FUTURE, organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-n", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    env["participant_service"].join_exchange(ex.exchange_id, user_id="alice")
    assert env["gift_service"].get_my_gift_progress(
        ex.exchange_id, actor_user_id="alice"
    ) is None


def test_update_and_get_own_progress(env):
    ex = drawn(env)
    svc = env["gift_service"]
    p = svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="alice",
        status=GiftStatus.PLANNING, category="books",
        personalized=True,
    )
    assert p.giver_id != "alice"  # stored as participant_id
    assert p.status is GiftStatus.PLANNING
    mine = svc.get_my_gift_progress(ex.exchange_id, actor_user_id="alice")
    assert mine is not None and mine.status is GiftStatus.PLANNING
    # Bob has no record -> None, and cannot see alice's.
    assert svc.get_my_gift_progress(ex.exchange_id, actor_user_id="bob") is None


def test_update_requires_assignment(env):
    # OPEN exchange, participant joined, but no draw yet.
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=50.0, currency="USD",
        exchange_date=FUTURE, organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-n2", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    env["participant_service"].join_exchange(ex.exchange_id, user_id="alice")
    env["participant_service"].join_exchange(ex.exchange_id, user_id="bob")
    with pytest.raises(NoActiveGenerationError):
        env["gift_service"].update_my_gift_progress(
            ex.exchange_id, actor_user_id="alice",
            status=GiftStatus.PURCHASED,
        )


def test_progress_denied_for_nonparticipants_and_organizer_only(env):
    ex = drawn(env)
    svc = env["gift_service"]
    with pytest.raises(UnauthorizedError):
        svc.get_my_gift_progress(ex.exchange_id, actor_user_id="carol")
    with pytest.raises(UnauthorizedError):
        svc.update_my_gift_progress(
            ex.exchange_id, actor_user_id="carol",
            status=GiftStatus.PLANNING,
        )
    # ORGANIZER_ONLY organizer has no participant record.
    with pytest.raises(UnauthorizedError):
        svc.get_my_gift_progress(ex.exchange_id, actor_user_id="org")
    with pytest.raises(UnauthorizedError):
        svc.update_my_gift_progress(
            ex.exchange_id, actor_user_id="org",
            status=GiftStatus.PLANNING,
        )


def test_repeated_updates_are_upserts(env):
    ex = drawn(env, users=("alice", "bob", "carol"))
    svc = env["gift_service"]
    svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="alice", status=GiftStatus.NOT_STARTED
    )
    svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="alice",
        status=GiftStatus.PURCHASED,
        transferability=GiftTransferability.YES,
    )
    records = env["gifts"].list_by_exchange(ex.exchange_id)
    alice_records = [r for r in records if r.status is GiftStatus.PURCHASED]
    assert len(alice_records) == 1
    assert alice_records[0].transferability is GiftTransferability.YES


# --- organizer summary ---------------------------------------------------------


def test_summary_aggregate_only(env):
    ex = drawn(env, users=("alice", "bob", "carol"))
    svc = env["gift_service"]
    svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="alice", status=GiftStatus.PURCHASED
    )
    svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="bob",
        status=GiftStatus.WRAPPED_READY,
    )
    summary = svc.gift_progress_summary(
        ex.exchange_id, actor_user_id="org"
    )
    assert summary["has_active_draw"] is True
    assert summary["total"] == 3
    assert summary["by_status"] == {
        "not_started": 1,
        "planning": 0,
        "purchased": 1,
        "wrapped_ready": 1,
    }
    # No participant-identifying keys anywhere in the payload.
    flat = str(summary)
    for pid in ("prt-", "alice", "bob", "carol", "giver", "recipient"):
        assert pid not in flat


def test_summary_denied_for_participants_and_outsiders(env):
    ex = drawn(env)
    svc = env["gift_service"]
    with pytest.raises(UnauthorizedError):
        svc.gift_progress_summary(ex.exchange_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.gift_progress_summary(ex.exchange_id, actor_user_id="carol")


def test_summary_before_draw_is_empty_state(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=50.0, currency="USD",
        exchange_date=FUTURE, organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-n3", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    env["participant_service"].join_exchange(ex.exchange_id, user_id="alice")
    summary = env["gift_service"].gift_progress_summary(
        ex.exchange_id, actor_user_id="org"
    )
    assert summary == {
        "has_active_draw": False,
        "total": 0,
        "by_status": {
            "not_started": 0, "planning": 0,
            "purchased": 0, "wrapped_ready": 0,
        },
    }


def test_organizer_player_can_track_own_progress(env):
    ex = drawn(env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT)
    svc = env["gift_service"]
    # org is a JOINED participant in this mode -> participant endpoints work
    p = svc.update_my_gift_progress(
        ex.exchange_id, actor_user_id="org", status=GiftStatus.PLANNING
    )
    assert p.status is GiftStatus.PLANNING
    # ...and organizer summary still works for the same user.
    summary = svc.gift_progress_summary(
        ex.exchange_id, actor_user_id="org"
    )
    assert summary["by_status"]["planning"] == 1

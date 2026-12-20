"""Tests for AssignmentService (Phase 5D)."""

import inspect
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from matching.errors import InvalidMatchingError
from models import (
    Assignment,
    ExchangeStatus,
    OrganizerParticipationMode,
    ParticipantStatus,
    Restriction,
    User,
    WishlistItem,
)
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryParticipantRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
    NotFoundError,
    VersionConflictError,
)
from services import (
    AssignmentService,
    ConcurrentModificationError,
    DrawAlreadyExistsError,
    ExchangeService,
    InfeasibleDrawError,
    InvalidLifecycleTransitionError,
    OrphanedGenerationError,
    ParticipantService,
    UnauthorizedError,
    WishlistService,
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
    for uid in ("org", "alice", "bob", "carol", "dave"):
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
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "restrictions": restrictions,
        "wishlists": wishlists,
        "assignments": assignments,
        "exchange_service": exchange_service,
        "participant_service": participant_service,
        "wishlist_service": WishlistService(
            exchanges=exchanges,
            participants=participants,
            wishlists=wishlists,
        ),
        "assignment_service": AssignmentService(
            exchanges=exchanges,
            participants=participants,
            restrictions=restrictions,
            assignments=assignments,
            wishlists=wishlists,
        ),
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


def join(env, ex, user):
    return env["participant_service"].join_exchange(ex.exchange_id, user_id=user)


def drawn_exchange(env, users=("alice", "bob"), **kw):
    ex = open_exchange(env, **kw)
    for u in users:
        join(env, ex, u)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    return ex


# --- run_initial_draw ------------------------------------------------------------


def test_organizer_draw_success(env):
    ex = drawn_exchange(env)
    stored = env["exchanges"].get(ex.exchange_id)
    assert stored.status is ExchangeStatus.CLOSED
    assert stored.active_generation == 1
    gen = env["assignments"].get_generation(ex.exchange_id, 1)
    assert len(gen) == 2
    assert {a.giver_id for a in gen} == {a.recipient_id for a in gen}


def test_non_organizer_denied_draw(env):
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="alice"
        )


def test_draw_denied_in_non_open_states(env):
    # DRAFT
    ex = make_exchange(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )
    # COMPLETED
    ex2 = drawn_exchange(env, exchange_id="ex-done")
    env["exchange_service"].transition_status(
        ex2.exchange_id, actor_user_id="org", target=ExchangeStatus.COMPLETED
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_initial_draw(
            ex2.exchange_id, actor_user_id="org"
        )
    # CANCELLED
    ex3 = open_exchange(env, exchange_id="ex-cx")
    env["exchange_service"].transition_status(
        ex3.exchange_id, actor_user_id="org", target=ExchangeStatus.CANCELLED
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_initial_draw(
            ex3.exchange_id, actor_user_id="org"
        )


def test_draw_denied_when_closed_without_draw(env):
    ex = open_exchange(env)
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.CLOSED
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )


def test_insufficient_participants(env):
    ex = open_exchange(env)
    join(env, ex, "alice")  # only one active participant
    with pytest.raises(InfeasibleDrawError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )
    # nothing persisted
    with pytest.raises(NotFoundError):
        env["assignments"].get_generation(ex.exchange_id, 1)


def test_infeasible_restrictions(env):
    ex = open_exchange(env)
    a = join(env, ex, "alice")
    b = join(env, ex, "bob")
    svc = env["participant_service"]
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    svc.add_restriction(
        ex.exchange_id, actor_user_id="bob",
        giver_participant_id=b.participant_id,
        recipient_participant_id=a.participant_id,
    )
    with pytest.raises(InfeasibleDrawError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )


def test_repeated_draw_rejected(env):
    ex = drawn_exchange(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )


def test_organizer_only_excluded_from_draw(env):
    ex = drawn_exchange(env)  # ORGANIZER_ONLY, alice+bob only
    gen = env["assignments"].get_generation(ex.exchange_id, 1)
    assert len(gen) == 2
    org_participants = [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == "org"
    ]
    assert org_participants == []


def test_organizer_player_included_once(env):
    ex = drawn_exchange(
        env, users=("alice",),
        mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
    )
    gen = env["assignments"].get_generation(ex.exchange_id, 1)
    assert len(gen) == 2  # org-player + alice, each exactly once
    org_p = [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == "org"
    ][0]
    givers = [a.giver_id for a in gen]
    recipients = [a.recipient_id for a in gen]
    assert givers.count(org_p.participant_id) == 1
    assert recipients.count(org_p.participant_id) == 1


def test_dropped_and_removed_excluded_from_draw(env):
    ex = open_exchange(env)
    a = join(env, ex, "alice")
    b = join(env, ex, "bob")
    join(env, ex, "carol")
    join(env, ex, "dave")
    env["participant_service"].leave_exchange(
        ex.exchange_id, a.participant_id, actor_user_id="alice"
    )
    env["participant_service"].update_status(
        ex.exchange_id, b.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    gen = env["assignments"].get_generation(ex.exchange_id, 1)
    excluded = {a.participant_id, b.participant_id}
    assert len(gen) == 2  # carol + dave only
    assert all(
        x.giver_id not in excluded and x.recipient_id not in excluded
        for x in gen
    )


def test_invalid_engine_output_not_persisted(env, monkeypatch):
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    # Engine regression: solver returns a mismatched giver/recipient set.
    bad = [
        Assignment(
            exchange_id=ex.exchange_id,
            giver_id="g1",
            recipient_id="r1",
            generation=1,
            created_at=NOW,
        ),
        Assignment(
            exchange_id=ex.exchange_id,
            giver_id="g2",
            recipient_id="r2",
            generation=1,
            created_at=NOW,
        ),
    ]
    monkeypatch.setattr(
        "services.assignment_service.initial_draw", lambda *a, **k: bad
    )
    with pytest.raises(InvalidMatchingError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )
    # nothing persisted; exchange untouched
    assert env["exchanges"].get(ex.exchange_id).status is ExchangeStatus.OPEN
    with pytest.raises(NotFoundError):
        env["assignments"].get_generation(ex.exchange_id, 1)


# --- get_my_assignment -------------------------------------------------------------


def _my_pid(env, ex, user):
    return [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == user
    ][0].participant_id


def test_get_my_assignment_returns_only_own(env):
    ex = drawn_exchange(env, users=("alice", "bob", "carol"))
    mine = env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="alice"
    )
    assert mine is not None
    alice_pid = _my_pid(env, ex, "alice")
    stored = env["assignments"].get_for_giver(
        ex.exchange_id, 1, alice_pid
    )
    assert mine.recipient_participant_id == stored.recipient_id
    assert mine.generation == 1
    # DTO exposes no mapping, no giver field, and no stable user IDs
    assert not hasattr(mine, "giver_id")
    assert not hasattr(mine, "recipient_user_id")
    assert set(type(mine).__dataclass_fields__) == {
        "exchange_id", "generation",
        "recipient_participant_id",
    }


def test_get_my_assignment_before_draw_returns_none(env):
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    assert env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="alice"
    ) is None


def test_assignment_access_denied(env):
    ex = drawn_exchange(env)
    svc = env["assignment_service"]
    with pytest.raises(UnauthorizedError):
        svc.get_my_assignment(ex.exchange_id, actor_user_id="carol")
    with pytest.raises(UnauthorizedError):
        svc.get_my_assignment(ex.exchange_id, actor_user_id="org")
    # dropped participant denied even though assignment exists —
    # simulate the post-draw DROPPED_OUT state at repository level
    # (the service path is RecoveryService.request_dropout).
    p = [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == "alice"
    ][0]
    env["participants"].update_status(
        ex.exchange_id, p.participant_id, ParticipantStatus.DROPPED_OUT
    )
    with pytest.raises(UnauthorizedError):
        svc.get_my_assignment(ex.exchange_id, actor_user_id="alice")


def test_active_generation_pointer_used(env):
    # Simulate a later generation (e.g. future recovery): readers must
    # follow exchange.active_generation, not the newest stored record.
    ex = drawn_exchange(env)
    svc = env["assignment_service"]
    gen1 = svc.get_my_assignment(ex.exchange_id, actor_user_id="alice")
    # store a gen-2 mapping and point the exchange at it
    participants = env["participants"].list_by_exchange(ex.exchange_id)
    ids = [p.participant_id for p in participants]
    gen2 = [
        Assignment(
            exchange_id=ex.exchange_id,
            giver_id=ids[0],
            recipient_id=ids[1],
            generation=2,
            created_at=NOW,
        ),
        Assignment(
            exchange_id=ex.exchange_id,
            giver_id=ids[1],
            recipient_id=ids[0],
            generation=2,
            created_at=NOW,
        ),
    ]
    env["assignments"].replace_generation(ex.exchange_id, 2, gen2)
    current = env["exchanges"].get(ex.exchange_id)
    env["exchanges"].update(
        replace(current, active_generation=2, version=current.version + 1)
    )
    gen2_view = svc.get_my_assignment(ex.exchange_id, actor_user_id="alice")
    alice_pid = _my_pid(env, ex, "alice")
    expected = gen2[0] if gen2[0].giver_id == alice_pid else gen2[1]
    assert gen2_view.recipient_participant_id == expected.recipient_id
    assert gen2_view is not None and gen2_view.generation == 2
    assert gen1 is not None  # gen-1 view object still valid historically


def test_no_arbitrary_giver_or_recipient_params(env):
    import inspect as _inspect

    for name in ("get_my_assignment",
                 "get_assigned_recipient_wishlist"):
        params = _inspect.signature(
            AssignmentService.__dict__[name]
        ).parameters
        assert "giver_id" not in params
        assert "recipient_id" not in params
        assert "participant_id" not in params


def test_no_organizer_mapping_method(env):
    public = {
        n for n, f in inspect.getmembers(
            AssignmentService, predicate=inspect.isfunction
        )
        if not n.startswith("_")
    }
    # The entire participant/organizer-facing surface: no method can
    # return the full mapping or enumerate assignments.
    assert public == {
        "run_initial_draw",
        "run_redraw",
        "get_my_assignment",
        "get_assigned_recipient_wishlist",
    }


# --- assigned recipient wishlist ----------------------------------------------------


def test_assigned_recipient_wishlist(env):
    ex = drawn_exchange(env, users=("alice", "bob", "carol"))
    svc = env["assignment_service"]
    alice_pid = _my_pid(env, ex, "alice")
    stored = env["assignments"].get_for_giver(ex.exchange_id, 1, alice_pid)
    # give the recipient a wishlist directly via the repository
    # (the exchange is CLOSED post-draw, so the service rightly refuses).
    from models import Wishlist

    env["wishlists"].save(
        Wishlist(
            wishlist_id="wl-r",
            participant_id=stored.recipient_id,
            items=[WishlistItem(item_id="i1", title="Thing")],
            updated_at=NOW,
        ),
        ex.exchange_id,
    )
    wl = svc.get_assigned_recipient_wishlist(
        ex.exchange_id, actor_user_id="alice"
    )
    assert wl is not None
    assert wl.participant_id == stored.recipient_id
    recipient_participant = [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participant_id == stored.recipient_id
    ][0]
    assert wl.participant_id == recipient_participant.participant_id


def test_assigned_recipient_wishlist_none_cases(env):
    ex = drawn_exchange(env)
    svc = env["assignment_service"]
    # recipient has no wishlist -> None
    assert svc.get_assigned_recipient_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ) is None
    # before draw -> None
    ex2 = open_exchange(env, exchange_id="ex-2")
    join(env, ex2, "alice")
    join(env, ex2, "bob")
    assert svc.get_assigned_recipient_wishlist(
        ex2.exchange_id, actor_user_id="alice"
    ) is None


def test_dto_has_no_mapping_fields(env):
    from services.assignment_service import MyAssignment

    fields = {f for f in MyAssignment.__dataclass_fields__}
    assert fields == {
        "exchange_id", "generation",
        "recipient_participant_id",
    }


# --- draw consistency corrections -------------------------------------------------


def _store_gen1(env, ex):
    """Persist a valid generation-1 mapping directly via the repository,
    bypassing the service (simulating a partially committed draw)."""
    participants = env["participants"].list_by_exchange(ex.exchange_id)
    ids = sorted(p.participant_id for p in participants if
                 p.participation_status is ParticipantStatus.JOINED)
    assert len(ids) >= 2
    rows = [
        Assignment(
            exchange_id=ex.exchange_id,
            giver_id=ids[i],
            recipient_id=ids[(i + 1) % len(ids)],
            generation=1,
            created_at=NOW,
        )
        for i in range(len(ids))
    ]
    env["assignments"].replace_generation(ex.exchange_id, 1, rows)
    return rows


def test_orphaned_generation_rejects_draw(env):
    # Generation stored but active_generation still None (crash between
    # the two writes). The draw must NOT proceed or overwrite.
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    orphan = _store_gen1(env, ex)
    with pytest.raises(OrphanedGenerationError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )
    # stored generation untouched
    assert env["assignments"].get_generation(ex.exchange_id, 1) == tuple(
        sorted(orphan, key=lambda a: a.giver_id)
    )
    assert env["exchanges"].get(ex.exchange_id).active_generation is None


def test_active_generation_set_rejects_draw(env):
    # Simulate: exchange reopened manually while active_generation=1.
    ex = drawn_exchange(env)
    stored = env["exchanges"].get(ex.exchange_id)
    env["exchanges"].update(
        replace(stored, status=ExchangeStatus.OPEN)
    )
    before = env["assignments"].get_generation(ex.exchange_id, 1)
    with pytest.raises(DrawAlreadyExistsError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org"
        )
    assert env["assignments"].get_generation(ex.exchange_id, 1) == before


def test_draw_never_overwrites_existing_generation(env):
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    _store_gen1(env, ex)
    with pytest.raises(OrphanedGenerationError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org", seed=99
        )
    # generation count still exactly {1}
    assert env["assignments"].list_generations(ex.exchange_id) == (1,)


def test_stale_exchange_update_rejected(env):
    # Repository-level compare-and-swap on Exchange.version.
    ex = open_exchange(env)
    v1 = env["exchanges"].get(ex.exchange_id).version
    env["exchanges"].update(
        replace(env["exchanges"].get(ex.exchange_id), version=v1 + 1),
        expected_version=v1,
    )
    # now a write based on the OLD version must fail
    with pytest.raises(VersionConflictError):
        env["exchanges"].update(
            replace(env["exchanges"].get(ex.exchange_id),
                    version=v1 + 2),
            expected_version=v1,
        )
    # matching version succeeds (stored is now v1 + 1)
    env["exchanges"].update(
        replace(env["exchanges"].get(ex.exchange_id),
                version=v1 + 2),
        expected_version=v1 + 1,
    )


def test_concurrent_draw_second_attempt_fails(env, monkeypatch):
    # Simulate a concurrent mutation between the service's read and its
    # final exchange update: bump the version inside replace_generation.
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    svc = env["assignment_service"]
    real_replace = env["assignments"].replace_generation

    def racing_replace(exchange_id, generation, assignments):
        real_replace(exchange_id, generation, assignments)
        # a concurrent writer bumps the exchange version mid-draw
        cur = env["exchanges"].get(exchange_id)
        env["exchanges"].update(
            replace(cur, version=cur.version + 1)
        )

    monkeypatch.setattr(
        env["assignments"], "replace_generation", racing_replace
    )
    with pytest.raises(ConcurrentModificationError):
        svc.run_initial_draw(ex.exchange_id, actor_user_id="org")
    # exchange was NOT closed/activated
    stored = env["exchanges"].get(ex.exchange_id)
    assert stored.status is ExchangeStatus.OPEN
    assert stored.active_generation is None
    # the persisted generation is now an orphan; retry is rejected
    with pytest.raises(OrphanedGenerationError):
        svc.run_initial_draw(ex.exchange_id, actor_user_id="org")


def test_reads_never_fall_back_to_newest_generation(env):
    ex = drawn_exchange(env)
    svc = env["assignment_service"]
    gen1 = svc.get_my_assignment(ex.exchange_id, actor_user_id="alice")
    # store a different gen-2 but do NOT activate it
    participants = env["participants"].list_by_exchange(ex.exchange_id)
    ids = sorted(p.participant_id for p in participants)
    env["assignments"].replace_generation(
        ex.exchange_id, 2,
        [
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[0],
                       recipient_id=ids[1], generation=2, created_at=NOW),
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[1],
                       recipient_id=ids[0], generation=2, created_at=NOW),
        ],
    )
    after = svc.get_my_assignment(ex.exchange_id, actor_user_id="alice")
    assert after.generation == 1
    assert after.recipient_participant_id == gen1.recipient_participant_id


# --- atomic draw via UnitOfWork -------------------------------------------------


def _uow_service(env):
    from repositories import (
        InMemoryGiftProgressRepository,
        InMemoryPendingRecoveryRepository,
        InMemoryUnitOfWork,
    )

    uow = InMemoryUnitOfWork(
        exchanges=env["exchanges"],
        participants=env["participants"],
        restrictions=env["restrictions"],
        wishlists=env["wishlists"],
        assignments=env["assignments"],
        gifts=InMemoryGiftProgressRepository(),
        proposals=InMemoryPendingRecoveryRepository(),
    )
    return AssignmentService(
        exchanges=env["exchanges"],
        participants=env["participants"],
        restrictions=env["restrictions"],
        assignments=env["assignments"],
        wishlists=env["wishlists"],
        unit_of_work=uow,
    )


def test_draw_via_unit_of_work_success(env):

    svc = _uow_service(env)
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    svc.run_initial_draw(ex.exchange_id, actor_user_id="org", seed=1)
    stored = env["exchanges"].get(ex.exchange_id)
    assert stored.status is ExchangeStatus.CLOSED
    assert stored.active_generation == 1
    assert len(env["assignments"].get_generation(ex.exchange_id, 1)) == 2


def test_draw_via_unit_of_work_repeat_rejected(env):
    svc = _uow_service(env)
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    svc.run_initial_draw(ex.exchange_id, actor_user_id="org", seed=1)
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.run_initial_draw(ex.exchange_id, actor_user_id="org", seed=1)


# --- dummy participants in the draw ------------------------------------------


def test_draw_includes_dummy_marked_participants(env):
    """Dummy-seeded participants (dummy- user_ids, prt-dummy- ids) are
    ordinary JOINED roster rows — the real matching engine treats them
    identically to real participants."""
    ex = open_exchange(env)
    for u in ("alice", "bob", "carol"):
        join(env, ex, u)
    # Mirror what scripts/seed_dummies.py writes: dummy user + participant.
    env["users"].add(User("dummy-a1b2c3", "dummy-a1b2c3@santaproof.test",
                          "Dummy One", NOW))
    env["users"].add(User("dummy-d4e5f6", "dummy-d4e5f6@santaproof.test",
                          "Dummy Two", NOW))
    env["participant_service"].join_exchange(
        ex.exchange_id, user_id="dummy-a1b2c3",
        participant_id="prt-dummy-a1b2c3",
    )
    env["participant_service"].join_exchange(
        ex.exchange_id, user_id="dummy-d4e5f6",
        participant_id="prt-dummy-d4e5f6",
    )
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=7
    )
    gen = env["assignments"].get_generation(ex.exchange_id, 1)
    pids = {p.participant_id for p in env["participants"].list_by_exchange(
        ex.exchange_id)}
    assert len(gen) == len(pids) == 5
    # Everyone gives and receives exactly once; no self-assignments.
    assert {a.giver_id for a in gen} == pids
    assert {a.recipient_id for a in gen} == pids
    assert all(a.giver_id != a.recipient_id for a in gen)
    assert len({a.recipient_id for a in gen}) == len(gen)
    # Dummy participants are in the mapping like anyone else.
    assert "prt-dummy-a1b2c3" in {a.giver_id for a in gen}
    assert "prt-dummy-d4e5f6" in {a.recipient_id for a in gen}


def test_draw_with_dummy_and_impossible_restriction_fails_safely(env):
    """Restrictions involving dummy participants are enforced by the
    same engine; an impossible combination fails with a clean error and
    persists nothing."""
    ex = open_exchange(env)
    join(env, ex, "alice")
    join(env, ex, "bob")
    env["users"].add(User("dummy-ff00", "dummy-ff00@santaproof.test",
                          "Dummy", NOW))
    dummy = env["participant_service"].join_exchange(
        ex.exchange_id, user_id="dummy-ff00",
        participant_id="prt-dummy-ff00",
    )
    alice = next(p for p in env["participants"].list_by_exchange(
        ex.exchange_id) if p.user_id == "alice")
    bob = next(p for p in env["participants"].list_by_exchange(
        ex.exchange_id) if p.user_id == "bob")
    # alice cannot give to bob AND bob cannot give to alice AND alice
    # cannot give to the dummy, while the dummy cannot give to alice —
    # with 3 participants this leaves alice with only herself as a
    # valid recipient: infeasible.
    for giver, recip in (
        (alice, bob), (bob, alice), (alice, dummy), (dummy, alice),
    ):
        env["restrictions"].add(
            Restriction(
                exchange_id=ex.exchange_id,
                giver_id=giver.participant_id,
                recipient_id=recip.participant_id,
            )
        )
    with pytest.raises(InfeasibleDrawError):
        env["assignment_service"].run_initial_draw(
            ex.exchange_id, actor_user_id="org", seed=3
        )
    # Nothing persisted: no generations, exchange still OPEN.
    assert env["assignments"].list_generations(ex.exchange_id) == ()
    assert env["exchanges"].get(ex.exchange_id).status is (
        ExchangeStatus.OPEN
    )

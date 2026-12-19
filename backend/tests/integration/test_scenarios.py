"""End-to-end integration scenarios A–G: draw, wishlists, dropout,
recovery approval/rejection/retry, infeasible and truncated searches."""

from datetime import UTC, datetime

import pytest

from models import (
    ExchangeStatus,
    GiftStatus,
    OrganizerParticipationMode,
    ParticipantStatus,
    RecoveryStatus,
    Restriction,
    Wishlist,
    WishlistItem,
)
from recovery.candidate_generator import CandidateSearchResult
from services import (
    AssignmentsUnavailableError,
    InvalidLifecycleTransitionError,
    UnauthorizedError,
)

from .helpers import (
    active_generation,
    add_restriction,
    create_exchange,
    create_wishlist,
    drawn_exchange,
    generation,
    join,
    open_exchange,
    participant_id,
    set_gift,
    stored_generations,
)

SIX = ("alice", "bob", "carol", "dave", "erin", "frank")


# === A. Organizer-only exchange ==================================================


def test_a_organizer_only_full_draw_flow(env):
    ex = create_exchange(env, exchange_id="ex-a")
    # organizer is NOT a participant
    assert env["participants"].list_by_exchange(ex.exchange_id) == ()
    open_exchange(env, ex)
    for u in ("alice", "bob", "carol"):
        join(env, ex, u)
    # wishlists while OPEN (pre-draw edit window)
    for u in ("alice", "bob", "carol"):
        create_wishlist(env, ex, u, f"{u}-item")

    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=7
    )
    closed = env["exchanges"].get(ex.exchange_id)
    assert closed.status is ExchangeStatus.CLOSED
    assert closed.active_generation == 1

    # generation covers exactly the JOINED participants
    joined_ids = {
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }
    gen1 = generation(env, ex, 1)
    assert {a.giver_id for a in gen1} == joined_ids
    assert {a.recipient_id for a in gen1} == joined_ids

    # organizer cannot act as participant
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="org"
        )
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_assigned_recipient_wishlist(
            ex.exchange_id, actor_user_id="org"
        )
    # organizer roster access works but exposes no mapping
    roster = env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    )
    assert len(roster) == 3
    assert not any(hasattr(p, "recipient_id") for p in roster)

    # each participant sees only their own assignment
    for u in ("alice", "bob", "carol"):
        mine = env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id=u
        )
        assert mine is not None
        assert mine.generation == 1
        own = next(a for a in gen1 if a.giver_id == participant_id(env, ex, u))
        assert mine.recipient_participant_id == own.recipient_id
        # assigned-recipient wishlist is exactly the recipient's own
        wl = env["assignment_service"].get_assigned_recipient_wishlist(
            ex.exchange_id, actor_user_id=u
        )
        assert wl is not None
        assert wl.participant_id == own.recipient_id


# === B. Organizer-and-player ======================================================


def test_b_organizer_player_full_flow(env):
    mode = OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    ex = create_exchange(env, mode=mode, exchange_id="ex-b")
    org_pid = participant_id(env, ex, "org")
    assert env["participants"].get(ex.exchange_id, org_pid)

    # organizer-player can prepare a wishlist during DRAFT
    create_wishlist(env, ex, "org", "org-item")
    open_exchange(env, ex)
    for u in ("alice", "bob", "carol"):
        join(env, ex, u)
        create_wishlist(env, ex, u, f"{u}-item")

    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=3
    )
    gen1 = generation(env, ex, 1)
    # organizer-player included exactly once as giver and recipient
    assert [a.giver_id for a in gen1].count(org_pid) == 1
    assert [a.recipient_id for a in gen1].count(org_pid) == 1
    assert len(gen1) == 4

    # organizer-player reads own assignment + assigned wishlist
    mine = env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="org"
    )
    assert mine is not None
    wl = env["assignment_service"].get_assigned_recipient_wishlist(
        ex.exchange_id, actor_user_id="org"
    )
    assert wl is not None
    assert wl.participant_id == mine.recipient_participant_id

    # organizer privileges still expose no mapping: public surface only
    public = {
        n
        for n in dir(env["assignment_service"])
        if not n.startswith("_")
    }
    assert not any("all" in n or "mapping" in n or "list" in n
                   for n in public if n != "get_assigned_recipient_wishlist")

    # restriction reads remain giver-scoped for the organizer-player.
    # Post-draw restrictions are service-blocked, so inject at repository
    # level — this exercises read-scoping, not the write path.
    env["restrictions"].add(
        Restriction(
            exchange_id=ex.exchange_id,
            giver_id=org_pid,
            recipient_id=participant_id(env, ex, "alice"),
        )
    )
    env["restrictions"].add(
        Restriction(
            exchange_id=ex.exchange_id,
            giver_id=participant_id(env, ex, "alice"),
            recipient_id=participant_id(env, ex, "bob"),
        )
    )
    org_restrictions = env["participant_service"].list_restrictions(
        ex.exchange_id, actor_user_id="org"
    )
    assert len(org_restrictions) == 1
    assert org_restrictions[0].giver_id == org_pid


# === C. Wishlist privacy and lifecycle ==========================================


def test_c_wishlist_lifecycle_and_privacy(env):
    ex = create_exchange(env, exchange_id="ex-c")
    open_exchange(env, ex)
    join(env, ex, "alice")
    join(env, ex, "bob")
    wsvc = env["wishlist_service"]

    # create -> update -> read own
    wsvc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice",
        items=[{"item_id": "i1", "title": "Kettle"}],
    )
    wsvc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="alice",
        items=[{"item_id": "i2", "title": "Mug"}],
    )
    wl = wsvc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert [i.item_id for i in wl.items] == ["i2"]

    # other participant cannot see or overwrite it
    assert wsvc.get_my_wishlist(
        ex.exchange_id, actor_user_id="bob"
    ) is None
    wsvc.create_or_update_wishlist(
        ex.exchange_id, actor_user_id="bob",
        items=[{"item_id": "b1", "title": "Bob gift"}],
    )
    assert [i.item_id for i in wsvc.get_my_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ).items] == ["i2"]

    # organizer-only has no wishlist access at all
    with pytest.raises(UnauthorizedError):
        wsvc.get_my_wishlist(ex.exchange_id, actor_user_id="org")

    # no participant-facing method accepts a target participant id
    import inspect

    for name in ("get_my_wishlist", "create_or_update_wishlist",
                 "delete_my_wishlist"):
        assert "participant_id" not in inspect.signature(
            type(wsvc).__dict__[name]
        ).parameters

    # draw -> CLOSED: edits blocked, reads of own still allowed
    join(env, ex, "carol")
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    with pytest.raises(UnauthorizedError):
        wsvc.create_or_update_wishlist(
            ex.exchange_id, actor_user_id="alice",
            items=[{"item_id": "i3", "title": "Late"}],
        )
    with pytest.raises(UnauthorizedError):
        wsvc.delete_my_wishlist(ex.exchange_id, actor_user_id="alice")
    assert wsvc.get_my_wishlist(
        ex.exchange_id, actor_user_id="alice"
    ).items[0].item_id == "i2"

    # dropped participant loses wishlist access
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="alice"
    )
    with pytest.raises(UnauthorizedError):
        wsvc.get_my_wishlist(ex.exchange_id, actor_user_id="alice")


# === D. Dropout + successful recovery ============================================


def _approval_exchange(env, exchange_id="ex-d"):
    """3 participants; personalized purchased gift on alice forces
    approval when her recipient must change."""
    ex = drawn_exchange(env, ("alice", "bob", "carol"), exchange_id=exchange_id)
    set_gift(
        env, ex, "alice",
        status=GiftStatus.PURCHASED,
        personalized=True,
    )
    for u in ("bob", "carol"):
        set_gift(env, ex, u, status=GiftStatus.NOT_STARTED)
    for u in ("alice", "bob", "carol"):
        create_wishlist_direct(env, ex, u)
    return ex


def create_wishlist_direct(env, ex, user):
    """Write a wishlist via the repository (exchange already CLOSED)."""
    env["wishlists"].save(
        Wishlist(
            wishlist_id=f"wl-{user}",
            participant_id=participant_id(env, ex, user),
            items=[WishlistItem(item_id=f"{user}-i", title="Gift")],
            updated_at=datetime.now(UTC),
        ),
        ex.exchange_id,
    )


def test_d_dropout_recovery_with_approval(env):
    ex = _approval_exchange(env)
    gen1_before = generation(env, ex, 1)

    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    carol_pid = participant_id(env, ex, "carol")
    assert env["participants"].get(
        ex.exchange_id, carol_pid
    ).participation_status is ParticipantStatus.DROPPED_OUT
    # old generation retained but roster-inconsistent -> reads blocked
    assert stored_generations(env, ex) == (1,)
    assert active_generation(env, ex) == 1
    for u in ("alice", "bob"):
        with pytest.raises(AssignmentsUnavailableError):
            env["assignment_service"].get_my_assignment(
                ex.exchange_id, actor_user_id=u
            )
        with pytest.raises(AssignmentsUnavailableError):
            env["assignment_service"].get_assigned_recipient_wishlist(
                ex.exchange_id, actor_user_id=u
            )
    # dropped participant denied outright
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="carol"
        )

    approved = env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert approved.status is RecoveryStatus.SUCCESS
    assert approved.generation == 2
    assert active_generation(env, ex) == 2
    assert stored_generations(env, ex) == (1, 2)

    # gen-2 covers exactly remaining JOINED participants
    remaining = {
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }
    gen2 = generation(env, ex, 2)
    assert {a.giver_id for a in gen2} == remaining
    assert {a.recipient_id for a in gen2} == remaining
    assert len(gen2) == 2
    # old generation untouched
    assert generation(env, ex, 1) == gen1_before

    # remaining participants read gen-2 assignments + recipient wishlists
    for u in ("alice", "bob"):
        mine = env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id=u
        )
        assert mine is not None and mine.generation == 2
        wl = env["assignment_service"].get_assigned_recipient_wishlist(
            ex.exchange_id, actor_user_id=u
        )
        assert wl is not None
        assert wl.participant_id == mine.recipient_participant_id
    # old generation never used as fallback: gen-1 pairs differ for at
    # least the changed givers, and reads report generation 2


# === E. Rejection and retry =======================================================


def test_e_reject_then_retry_then_approve(env):
    ex = _approval_exchange(env, exchange_id="ex-e")
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    # participant stays dropped; old gen stored, reads blocked
    assert env["participants"].get(
        ex.exchange_id, participant_id(env, ex, "carol")
    ).participation_status is ParticipantStatus.DROPPED_OUT
    assert stored_generations(env, ex) == (1,)
    assert active_generation(env, ex) == 1
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )

    # unauthorized actors cannot drive recovery
    carol_pid = participant_id(env, ex, "carol")
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="alice"
        )
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].reject_recovery(
            ex.exchange_id, actor_user_id="bob"
        )
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].retry_recovery(
            ex.exchange_id, actor_user_id="alice",
            participant_id=carol_pid,
        )
    # org retrying a NON-dropped participant -> lifecycle error, not auth
    with pytest.raises(InvalidLifecycleTransitionError):
        env["recovery_service"].retry_recovery(
            ex.exchange_id, actor_user_id="org",
            participant_id=participant_id(env, ex, "alice"),
        )

    # organizer retries -> fresh proposal -> still pending until approve
    retry = env["recovery_service"].retry_recovery(
        ex.exchange_id, actor_user_id="org", participant_id=carol_pid
    )
    assert retry.status is RecoveryStatus.REQUIRES_APPROVAL
    assert active_generation(env, ex) == 1
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert active_generation(env, ex) == 2
    assert env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="alice"
    ).generation == 2


# === F. Infeasible recovery =======================================================


def test_f_infeasible_recovery(env):
    # 4 participants; mutual alice<->bob restrictions keep gen-1 valid
    # but make post-dropout matching provably impossible.
    ex = create_exchange(env, exchange_id="ex-f")
    open_exchange(env, ex)
    for u in ("alice", "bob", "carol", "dave"):
        join(env, ex, u)
    add_restriction(env, ex, "alice", "bob")
    add_restriction(env, ex, "bob", "alice")
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    assert active_generation(env, ex) == 1

    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="dave"
    )
    assert result.status is RecoveryStatus.NO_VALID_PLAN
    # dropout recorded; no new generation; old one stored but blocked
    assert env["participants"].get(
        ex.exchange_id, participant_id(env, ex, "dave")
    ).participation_status is ParticipantStatus.DROPPED_OUT
    assert stored_generations(env, ex) == (1,)
    assert active_generation(env, ex) == 1
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )
    # result carries only safe aggregate info
    assert not hasattr(result, "mapping")
    assert not hasattr(result, "assignments")


# === G. Truncated / failed recovery ===============================================


def _remaining_derangement(env, ex, dropped_user):
    """A simple cyclic derangement over the remaining JOINED ids —
    valid when no restrictions forbid it."""
    dropped_pid = participant_id(env, ex, dropped_user)
    ids = sorted(
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
        and p.participant_id != dropped_pid
    )
    return tuple(
        (g, ids[(i + 1) % len(ids)]) for i, g in enumerate(ids)
    )


def test_g_failed_recovery_blocks_reads(env, monkeypatch):
    ex = drawn_exchange(env, SIX, exchange_id="ex-g1")
    for u in SIX:
        set_gift(env, ex, u, status=GiftStatus.NOT_STARTED)

    def empty_truncated(context, **kwargs):
        return CandidateSearchResult((), 0, exhausted=False, truncated=True)

    monkeypatch.setattr(
        "recovery.recovery_engine.generate_candidates", empty_truncated
    )
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.FAILED
    assert active_generation(env, ex) == 1
    assert stored_generations(env, ex) == (1,)
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )


def test_g_truncated_with_candidate_requires_approval(env, monkeypatch):
    ex = drawn_exchange(env, ("alice", "bob", "carol", "dave"),
                        exchange_id="ex-g2")
    for u in ("alice", "bob", "carol", "dave"):
        set_gift(env, ex, u, status=GiftStatus.NOT_STARTED)
    mapping = _remaining_derangement(env, ex, "carol")

    def truncated_one(context, **kwargs):
        return CandidateSearchResult(
            (mapping,), 1, exhausted=False, truncated=True
        )

    monkeypatch.setattr(
        "recovery.recovery_engine.generate_candidates", truncated_one
    )
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # truncated search can never silently succeed
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    assert result.requires_organizer_approval is True
    assert active_generation(env, ex) == 1
    assert stored_generations(env, ex) == (1,)
    # approve -> gen 2 active with exactly the remaining roster
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert active_generation(env, ex) == 2
    remaining = {
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }
    gen2 = generation(env, ex, 2)
    assert {a.giver_id for a in gen2} == remaining
    assert {a.recipient_id for a in gen2} == remaining

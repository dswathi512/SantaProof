"""Phase 6E.2 — authorization enforcement tests.

Service-level coverage for the reviewed policy matrix:
actor-aware exchange reads, post-draw roster integrity, restriction
lifecycle guards, rejoin denial, and the shared ``_authz`` predicates.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from models import (
    ExchangeStatus,
    OrganizerParticipationMode,
    Participant,
    ParticipantStatus,
    User,
)
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryParticipantRepository,
    InMemoryPendingRecoveryRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
)
from services import (
    AssignmentService,
    ExchangeNotFoundError,
    ExchangeService,
    InvalidLifecycleTransitionError,
    NoActiveGenerationError,
    ParticipantService,
    RecoveryService,
    UnauthorizedError,
    WishlistService,
)
from services._authz import (
    require_joined_participant,
    require_organizer,
    require_roster_access,
)
from services.errors import DuplicateParticipationError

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
    for uid in ("org", "alice", "bob", "carol", "dave"):
        users.add(User(uid, f"{uid}@example.com", uid.title(), NOW))
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "restrictions": restrictions,
        "wishlists_repo": wishlists,
        "assignments_repo": assignments,
        "exchange_service": ExchangeService(
            users=users, exchanges=exchanges, participants=participants
        ),
        "participant_service": ParticipantService(
            users=users,
            exchanges=exchanges,
            participants=participants,
            restrictions=restrictions,
        ),
        "wishlist_service": WishlistService(
            exchanges=exchanges, participants=participants, wishlists=wishlists
        ),
        "assignment_service": AssignmentService(
            exchanges=exchanges,
            participants=participants,
            restrictions=restrictions,
            assignments=assignments,
            wishlists=wishlists,
        ),
        "recovery_service": RecoveryService(
            exchanges=exchanges,
            participants=participants,
            restrictions=restrictions,
            assignments=assignments,
            wishlists=wishlists,
            gifts=gifts,
            proposals=InMemoryPendingRecoveryRepository(),
        ),
    }


def _exchange(env, mode=OrganizerParticipationMode.ORGANIZER_ONLY,
              exchange_id="ex-1", status=ExchangeStatus.DRAFT):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org",
        name="Xmas",
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=mode,
        exchange_id=exchange_id,
        created_at=NOW,
    )
    if status is not ExchangeStatus.DRAFT:
        # Drive through legal transitions only.
        env["exchange_service"].transition_status(
            ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
        )
        if status is ExchangeStatus.CLOSED:
            env["assignment_service"].run_initial_draw(
                ex.exchange_id, actor_user_id="org", seed=1
            )
        elif status is ExchangeStatus.COMPLETED:
            env["assignment_service"].run_initial_draw(
                ex.exchange_id, actor_user_id="org", seed=1
            )
            env["exchange_service"].transition_status(
                ex.exchange_id, actor_user_id="org",
                target=ExchangeStatus.COMPLETED,
            )
        elif status is ExchangeStatus.CANCELLED:
            env["exchange_service"].transition_status(
                ex.exchange_id, actor_user_id="org",
                target=ExchangeStatus.CANCELLED,
            )
    return env["exchanges"].get(ex.exchange_id)


def _join(env, ex, user):
    return env["participant_service"].join_exchange(
        ex.exchange_id, user_id=user
    )


def _pid(env, ex, user):
    return next(
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == user
    )


# === get_exchange_for_actor ==============================================


def test_metadata_organizer_only_allowed(env):
    ex = _exchange(env)
    assert (
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="org"
        ).exchange_id
        == ex.exchange_id
    )


def test_metadata_joined_participant_allowed(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    _join(env, ex, "alice")
    assert (
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="alice"
        ).exchange_id
        == ex.exchange_id
    )


def test_metadata_nonmember_is_not_found(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    _join(env, ex, "alice")
    with pytest.raises(ExchangeNotFoundError):
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="carol"
        )


def test_metadata_missing_exchange_not_found(env):
    with pytest.raises(ExchangeNotFoundError):
        env["exchange_service"].get_exchange_for_actor(
            "ex-ghost", actor_user_id="org"
        )


def test_metadata_dropped_out_denied(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    env["participant_service"].leave_exchange(
        ex.exchange_id, p.participant_id, actor_user_id="alice"
    )
    with pytest.raises(ExchangeNotFoundError):
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="alice"
        )


def test_metadata_removed_denied(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    env["participant_service"].update_status(
        ex.exchange_id, p.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    with pytest.raises(ExchangeNotFoundError):
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="alice"
        )


def test_metadata_organizer_player_denied_after_dropout(env):
    """An organizer who also participates keeps ORGANIZER access to
    metadata even after their participant record drops out."""
    ex = _exchange(
        env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        status=ExchangeStatus.OPEN,
    )
    org_pid = _pid(env, ex, "org")
    env["participant_service"].leave_exchange(
        ex.exchange_id, org_pid, actor_user_id="org"
    )
    # Still the organizer -> metadata allowed.
    assert (
        env["exchange_service"].get_exchange_for_actor(
            ex.exchange_id, actor_user_id="org"
        ).exchange_id
        == ex.exchange_id
    )
    # But participant-scoped reads are denied (no JOINED record).
    with pytest.raises(UnauthorizedError):
        env["wishlist_service"].get_my_wishlist(
            ex.exchange_id, actor_user_id="org"
        )


# === post-draw roster integrity ==========================================


def _drawn(env, users=("alice", "bob", "carol", "dave"), **kw):
    ex = _exchange(env, status=ExchangeStatus.OPEN, **kw)
    for u in users:
        _join(env, ex, u)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    return env["exchanges"].get(ex.exchange_id)


def test_post_draw_self_leave_denied(env):
    ex = _drawn(env)
    p = _pid(env, ex, "alice")
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, p, actor_user_id="alice"
        )


def test_post_draw_organizer_force_drop_denied(env):
    ex = _drawn(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, _pid(env, ex, "bob"),
            ParticipantStatus.DROPPED_OUT, actor_user_id="org",
        )


def test_post_draw_organizer_remove_denied(env):
    ex = _drawn(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, _pid(env, ex, "bob"),
            ParticipantStatus.REMOVED, actor_user_id="org",
        )


def test_post_draw_organizer_player_self_leave_denied(env):
    ex = _drawn(
        env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    )
    org_pid = _pid(env, ex, "org")
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, org_pid, actor_user_id="org"
        )


def test_completed_exchange_status_changes_denied(env):
    ex = _drawn(env, users=("alice", "bob"))
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org",
        target=ExchangeStatus.COMPLETED,
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, _pid(env, ex, "alice"),
            actor_user_id="alice",
        )


def test_pre_draw_status_changes_still_allowed(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    env["participant_service"].leave_exchange(
        ex.exchange_id, p.participant_id, actor_user_id="alice"
    )
    q = _join(env, ex, "bob")
    updated = env["participant_service"].update_status(
        ex.exchange_id, q.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    assert updated.participation_status is ParticipantStatus.REMOVED


def test_cancelled_exchange_roster_frozen(env):
    """CANCELLED is terminal: no roster mutation is permitted even
    though no assignment generation can exist."""
    ex = _exchange(env, status=ExchangeStatus.CANCELLED)
    env["participants"].add(
        Participant(
            participant_id="prt-x", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, "prt-x", ParticipantStatus.DROPPED_OUT,
            actor_user_id="org",
        )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, "prt-x", actor_user_id="alice",
        )


def test_denied_post_draw_changes_preserve_generation(env):
    """Failed status-change attempts must not disturb the active
    generation — remaining participants keep working assignments."""
    ex = _drawn(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, _pid(env, ex, "alice"), actor_user_id="alice"
        )
    mine = env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="bob"
    )
    assert mine is not None
    assert env["exchanges"].get(ex.exchange_id).active_generation == 1


def test_controlled_recovery_dropout_still_works(env):
    ex = _drawn(env, users=("alice", "bob", "carol", "dave"))
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="alice"
    )
    assert result.status.value in {"success", "requires_approval"}
    # Alice is DROPPED_OUT; others retain a consistent generation or a
    # pending proposal — never a silently broken roster.
    statuses = {
        p.user_id: p.participation_status.value
        for p in env["participants"].list_by_exchange(ex.exchange_id)
    }
    assert statuses["alice"] == "dropped_out"


# === restriction lifecycle ===============================================


def test_restriction_allowed_in_draft(env):
    """DRAFT is an editable lifecycle state — the guard must not block
    it. A second participant record is injected because join is
    OPEN-only."""
    ex = _exchange(
        env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    )
    env["participants"].add(
        Participant(
            participant_id="prt-a", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    r = env["participant_service"].add_restriction(
        ex.exchange_id, actor_user_id="org",
        giver_participant_id=_pid(env, ex, "org"),
        recipient_participant_id="prt-a",
    )
    assert r.giver_id == _pid(env, ex, "org")


def test_restriction_allowed_open(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    a = _join(env, ex, "alice")
    b = _join(env, ex, "bob")
    r = env["participant_service"].add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    assert r.giver_id == a.participant_id


def test_restriction_denied_post_draw_and_cancelled(env):
    for status, builder in (
        ("closed", lambda eid: _drawn(env, exchange_id=eid)),
        ("completed", lambda eid: _completed(env, eid)),
        ("cancelled", lambda eid: _cancelled(env, eid)),
    ):
        eid = f"ex-r-{status}"
        ex = builder(eid)
        with pytest.raises(InvalidLifecycleTransitionError):
            env["participant_service"].add_restriction(
                ex.exchange_id, actor_user_id="alice",
                giver_participant_id=_pid(env, ex, "alice"),
                recipient_participant_id=_pid(env, ex, "bob"),
            )


def _completed(env, exchange_id):
    ex = _drawn(env, exchange_id=exchange_id)
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org",
        target=ExchangeStatus.COMPLETED,
    )
    return env["exchanges"].get(ex.exchange_id)


def _cancelled(env, exchange_id):
    ex = _exchange(env, status=ExchangeStatus.OPEN, exchange_id=exchange_id)
    _join(env, ex, "alice")
    _join(env, ex, "bob")
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org",
        target=ExchangeStatus.CANCELLED,
    )
    return env["exchanges"].get(ex.exchange_id)


# === rejoin denial =======================================================


def test_dropped_out_cannot_rejoin(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    env["participant_service"].leave_exchange(
        ex.exchange_id, p.participant_id, actor_user_id="alice"
    )
    # exchange still OPEN — rejoin must fail on duplicate user_id and
    # must not silently reset the DROPPED_OUT record.
    with pytest.raises(DuplicateParticipationError):
        _join(env, ex, "alice")
    assert _pid(env, ex, "alice") == p.participant_id


def test_removed_cannot_rejoin(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    env["participant_service"].update_status(
        ex.exchange_id, p.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    with pytest.raises(DuplicateParticipationError):
        _join(env, ex, "alice")


# === shared _authz predicates ============================================


def test_require_organizer(env):
    ex = _exchange(env)
    require_organizer(ex, "org")
    with pytest.raises(UnauthorizedError):
        require_organizer(ex, "alice")


def test_require_joined_participant_predicates(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    got = require_joined_participant(
        env["participants"], ex.exchange_id, "alice"
    )
    assert got.participant_id == p.participant_id
    for actor in ("carol", "org"):
        with pytest.raises(UnauthorizedError):
            require_joined_participant(
                env["participants"], ex.exchange_id, actor
            )
    env["participant_service"].leave_exchange(
        ex.exchange_id, p.participant_id, actor_user_id="alice"
    )
    with pytest.raises(UnauthorizedError):
        require_joined_participant(
            env["participants"], ex.exchange_id, "alice"
        )


def test_require_roster_access_predicates(env):
    ex = _exchange(env, status=ExchangeStatus.OPEN)
    p = _join(env, ex, "alice")
    require_roster_access(ex, env["participants"], "org")
    require_roster_access(ex, env["participants"], "alice")
    with pytest.raises(UnauthorizedError):
        require_roster_access(ex, env["participants"], "carol")
    env["participant_service"].leave_exchange(
        ex.exchange_id, p.participant_id, actor_user_id="alice"
    )
    with pytest.raises(UnauthorizedError):
        require_roster_access(ex, env["participants"], "alice")


# === 6E.4 — authorization-before-lifecycle ordering ======================


def test_nonmember_post_draw_status_gets_authz_error_not_lifecycle(env):
    """Ordering: unauthorized callers must fail authorization BEFORE
    any lifecycle-specific error — no 409 oracle for non-members."""
    ex = _drawn(env)
    bob_pid = _pid(env, ex, "bob")
    with pytest.raises(UnauthorizedError):
        env["participant_service"].update_status(
            ex.exchange_id, bob_pid,
            ParticipantStatus.REMOVED, actor_user_id="carol",
        )
    with pytest.raises(UnauthorizedError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, bob_pid, actor_user_id="carol",
        )


def test_nonmember_missing_exchange_still_404(env):
    with pytest.raises(ExchangeNotFoundError):
        env["participant_service"].update_status(
            "ex-ghost", "prt-x", ParticipantStatus.DROPPED_OUT,
            actor_user_id="carol",
        )


def test_member_post_draw_status_gets_lifecycle_409(env):
    ex = _drawn(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, _pid(env, ex, "alice"),
            ParticipantStatus.DROPPED_OUT, actor_user_id="alice",
        )


def test_organizer_post_draw_removal_gets_lifecycle_409(env):
    ex = _drawn(env)
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, _pid(env, ex, "bob"),
            ParticipantStatus.REMOVED, actor_user_id="org",
        )


def test_denied_mutations_change_nothing(env):
    ex = _drawn(env)
    before = env["participants"].get(
        ex.exchange_id, _pid(env, ex, "alice")
    )
    for actor, pid, status in (
        ("carol", _pid(env, ex, "bob"), ParticipantStatus.REMOVED),
        ("alice", _pid(env, ex, "alice"), ParticipantStatus.DROPPED_OUT),
        ("org", _pid(env, ex, "bob"), ParticipantStatus.REMOVED),
    ):
        with pytest.raises((UnauthorizedError, InvalidLifecycleTransitionError)):
            env["participant_service"].update_status(
                ex.exchange_id, pid, status, actor_user_id=actor
            )
    after = env["participants"].get(ex.exchange_id, before.participant_id)
    assert after.participation_status is before.participation_status
    assert env["exchanges"].get(ex.exchange_id).active_generation == 1


def test_cancelled_leave_and_remove_frozen(env):
    ex = _exchange(env, status=ExchangeStatus.CANCELLED)
    env["participants"].add(
        Participant(
            participant_id="prt-a", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    env["participants"].add(
        Participant(
            participant_id="prt-b", exchange_id=ex.exchange_id,
            user_id="bob", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, "prt-a", actor_user_id="alice"
        )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].update_status(
            ex.exchange_id, "prt-b", ParticipantStatus.REMOVED,
            actor_user_id="org",
        )


def test_cancelled_nonmember_gets_authz_before_lifecycle(env):
    ex = _exchange(env, status=ExchangeStatus.CANCELLED)
    env["participants"].add(
        Participant(
            participant_id="prt-a", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    with pytest.raises(UnauthorizedError):
        env["participant_service"].leave_exchange(
            ex.exchange_id, "prt-a", actor_user_id="carol"
        )


def test_cancelled_restriction_authorized_denied(env):
    ex = _exchange(env, status=ExchangeStatus.CANCELLED)
    env["participants"].add(
        Participant(
            participant_id="prt-a", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    env["participants"].add(
        Participant(
            participant_id="prt-b", exchange_id=ex.exchange_id,
            user_id="bob", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["participant_service"].add_restriction(
            ex.exchange_id, actor_user_id="alice",
            giver_participant_id="prt-a", recipient_participant_id="prt-b",
        )


def test_closed_nonmember_restriction_gets_authz_error(env):
    """Unauthorized callers get 403-equivalent before the lifecycle 409
    on the restriction path too."""
    ex = _drawn(env)
    with pytest.raises(UnauthorizedError):
        env["participant_service"].add_restriction(
            ex.exchange_id, actor_user_id="carol",
            giver_participant_id=_pid(env, ex, "alice"),
            recipient_participant_id=_pid(env, ex, "bob"),
        )


def test_recovery_unavailable_in_cancelled(env):
    ex = _exchange(env, status=ExchangeStatus.CANCELLED)
    env["participants"].add(
        Participant(
            participant_id="prt-a", exchange_id=ex.exchange_id,
            user_id="alice", participation_status=ParticipantStatus.JOINED,
            joined_at=NOW,
        )
    )
    # CANCELLED has no generation, so recovery fails closed — either
    # the lifecycle guard or the missing-generation guard denies it.
    with pytest.raises(
        (InvalidLifecycleTransitionError, NoActiveGenerationError)
    ):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="alice"
        )


def test_recovery_dropout_still_works_closed(env):
    ex = _drawn(env, users=("alice", "bob", "carol", "dave"))
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="alice"
    )
    assert result.status.value in {"success", "requires_approval"}

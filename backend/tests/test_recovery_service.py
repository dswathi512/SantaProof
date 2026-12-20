"""Tests for RecoveryService (Phase 5E)."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from models import (
    Assignment,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    OrganizerParticipationMode,
    ParticipantStatus,
    PrivacyRisk,
    PurchaseDisruption,
    RecoveryProposalStatus,
    RecoveryResult,
    RecoveryStatus,
    Restriction,
    User,
)
from repositories import (
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryParticipantRepository,
    InMemoryPendingRecoveryRepository,
    InMemoryRestrictionRepository,
    InMemoryUnitOfWork,
    InMemoryUserRepository,
    InMemoryWishlistRepository,
    NotFoundError,
)
from services import (
    AssignmentService,
    AssignmentsUnavailableError,
    ConcurrentModificationError,
    ExchangeService,
    NoPendingRecoveryError,
    OrphanedGenerationError,
    ParticipantService,
    RecoveryPendingError,
    RecoveryService,
    StaleProposalError,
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
    for uid in ("org", "alice", "bob", "carol", "dave", "erin", "frank"):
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
    proposals = InMemoryPendingRecoveryRepository()
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "restrictions": restrictions,
        "wishlists": wishlists,
        "assignments": assignments,
        "gifts": gifts,
        "proposals": proposals,
        "exchange_service": exchange_service,
        "participant_service": participant_service,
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
            proposals=proposals,
        ),
    }


def drawn(env, users=("alice", "bob", "carol"), exchange_id="ex-1", **kw):
    """OPEN exchange -> join users -> initial draw -> CLOSED gen 1."""
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=kw.pop(
            "mode", OrganizerParticipationMode.ORGANIZER_ONLY
        ),
        exchange_id=exchange_id, created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    for u in users:
        env["participant_service"].join_exchange(ex.exchange_id, user_id=u)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    return env["exchanges"].get(exchange_id)


def pid(env, ex, user):
    return [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == user
    ][0].participant_id


def gift(env, ex, giver_pid, **kw):
    env["gifts"].save(GiftProgress(
        exchange_id=ex.exchange_id, giver_id=giver_pid,
        status=kw.pop("status", GiftStatus.NOT_STARTED), **kw,
    ))


def active_gen(env, ex):
    return env["exchanges"].get(ex.exchange_id).active_generation


# --- basic dropout + activation -------------------------------------------------


SIX = ("alice", "bob", "carol", "dave", "erin", "frank")


def test_dropout_recovers_without_approval(env):
    # 6 participants -> 5 remain; many valid derangements keep privacy
    # risk below HIGH and NOT_STARTED gifts need no review.
    ex = drawn(env, users=SIX)
    for u in SIX:
        gift(env, ex, pid(env, ex, u), status=GiftStatus.NOT_STARTED)
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.generation == 2
    assert active_gen(env, ex) == 2
    # old generation preserved for audit
    assert env["assignments"].list_generations(ex.exchange_id) == (1, 2)
    # dropped participant excluded from new generation
    carol_pid = pid(env, ex, "carol")
    gen2 = env["assignments"].get_generation(ex.exchange_id, 2)
    assert all(
        a.giver_id != carol_pid and a.recipient_id != carol_pid
        for a in gen2
    )
    # dropped participant status persisted
    assert env["participants"].get(
        ex.exchange_id, carol_pid
    ).participation_status is ParticipantStatus.DROPPED_OUT


def test_dropout_marks_dropped_even_when_no_plan(env):
    # 4 participants; mutual A<->B restrictions make the post-dropout
    # matching provably infeasible while the initial draw stays valid.
    svc = env["participant_service"]
    # restrictions must exist BEFORE the draw to keep gen-1 valid —
    # rebuild: create exchange manually with restrictions pre-draw.
    env2_ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="Y", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-infeasible", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        env2_ex.exchange_id, actor_user_id="org",
        target=ExchangeStatus.OPEN,
    )
    pa = env["participant_service"].join_exchange(
        env2_ex.exchange_id, user_id="alice"
    )
    pb = env["participant_service"].join_exchange(
        env2_ex.exchange_id, user_id="bob"
    )
    env["participant_service"].join_exchange(
        env2_ex.exchange_id, user_id="carol"
    )
    pd = env["participant_service"].join_exchange(
        env2_ex.exchange_id, user_id="dave"
    )
    svc.add_restriction(
        env2_ex.exchange_id, actor_user_id="alice",
        giver_participant_id=pa.participant_id,
        recipient_participant_id=pb.participant_id,
    )
    svc.add_restriction(
        env2_ex.exchange_id, actor_user_id="bob",
        giver_participant_id=pb.participant_id,
        recipient_participant_id=pa.participant_id,
    )
    env["assignment_service"].run_initial_draw(
        env2_ex.exchange_id, actor_user_id="org", seed=1
    )
    # drop dave -> remaining {alice,bob,carol}; every derangement uses
    # alice->bob or bob->alice, both forbidden -> NO_VALID_PLAN
    result = env["recovery_service"].request_dropout(
        env2_ex.exchange_id, actor_user_id="dave"
    )
    assert result.status is RecoveryStatus.NO_VALID_PLAN
    assert env["participants"].get(
        env2_ex.exchange_id, pd.participant_id
    ).participation_status is ParticipantStatus.DROPPED_OUT
    assert active_gen(env, env2_ex) == 1  # old generation still active


# --- approval workflow -----------------------------------------------------------


def _approval_scenario(env):
    """3 participants; drop one -> forced reassignment; give alice a
    purchased personalized gift so the changed plan needs approval."""
    ex = drawn(env)
    alice_pid = pid(env, ex, "alice")
    gift(
        env, ex, alice_pid,
        status=GiftStatus.PURCHASED,
        transferability=None,
        personalized=True,
    )
    return ex, alice_pid


def test_dropout_requiring_approval_keeps_old_generation(env):
    ex, _ = _approval_scenario(env)
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    # Diagnostics are organizer-only — the participant outcome carries
    # status + generation, nothing else.
    assert set(type(result).__dataclass_fields__) == {"status", "generation"}
    assert active_gen(env, ex) == 1  # unchanged while pending
    assert env["assignments"].list_generations(ex.exchange_id) == (1,)


def test_approve_activates_exactly_one_generation(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    result = env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.generation == 2
    assert active_gen(env, ex) == 2
    assert env["assignments"].list_generations(ex.exchange_id) == (1, 2)


def test_reject_keeps_old_generation(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert active_gen(env, ex) == 1
    assert env["assignments"].list_generations(ex.exchange_id) == (1,)
    # participant remains dropped; stable state
    carol_pid = pid(env, ex, "carol")
    assert env["participants"].get(
        ex.exchange_id, carol_pid
    ).participation_status is ParticipantStatus.DROPPED_OUT
    # approve after reject -> nothing pending
    with pytest.raises(NoPendingRecoveryError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )


def test_participant_cannot_approve(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="alice"
        )
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].reject_recovery(
            ex.exchange_id, actor_user_id="alice"
        )


def test_duplicate_approval_rejected(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    with pytest.raises(NoPendingRecoveryError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    assert active_gen(env, ex) == 2
    assert env["assignments"].list_generations(ex.exchange_id) == (1, 2)


def test_stale_proposal_rejected_on_roster_change(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # roster drift while approval is pending -> signature mismatch.
    # Post-draw status changes are service-blocked, so simulate the
    # out-of-band drift at repository level.
    bob_pid = pid(env, ex, "bob")
    env["participants"].update_status(
        ex.exchange_id, bob_pid, ParticipantStatus.REMOVED
    )
    with pytest.raises(StaleProposalError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    assert active_gen(env, ex) == 1


def test_stale_proposal_rejected_on_version_change(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # any exchange mutation bumps version -> stale (CLOSED->COMPLETED
    # is a valid transition and keeps the exchange recoverable)
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org",
        target=ExchangeStatus.COMPLETED,
    )
    with pytest.raises(StaleProposalError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )


def test_retry_recovery_after_rejection(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    carol_pid = pid(env, ex, "carol")
    result = env["recovery_service"].retry_recovery(
        ex.exchange_id, actor_user_id="org", participant_id=carol_pid
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert active_gen(env, ex) == 2


def test_pending_blocks_second_dropout(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # a different participant cannot start another recovery meanwhile
    with pytest.raises(RecoveryPendingError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="alice"
        )


# --- authorization -----------------------------------------------------------------


def test_outsider_cannot_dropout(env):
    ex = drawn(env)
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="dave"
        )


def test_organizer_only_cannot_dropout(env):
    ex = drawn(env)  # ORGANIZER_ONLY
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="org"
        )


def test_organizer_player_dropout_uses_same_path(env):
    ex = drawn(
        env, users=SIX,
        mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
    )
    for u in ("org",) + SIX:
        gift(env, ex, pid(env, ex, u), status=GiftStatus.NOT_STARTED)
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="org"
    )
    # same path as any participant: may need approval; activate either way
    if result.status is RecoveryStatus.REQUIRES_APPROVAL:
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    org_pid = pid(env, ex, "org")
    gen2 = env["assignments"].get_generation(ex.exchange_id, 2)
    assert all(
        a.giver_id != org_pid and a.recipient_id != org_pid for a in gen2
    )


def test_duplicate_dropout_rejected(env):
    ex = drawn(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # already dropped -> unauthorized (no JOINED record semantics change)
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="carol"
        )


def test_dropped_loses_assignment_access(env):
    ex = drawn(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    svc = env["assignment_service"]
    with pytest.raises(UnauthorizedError):
        svc.get_my_assignment(ex.exchange_id, actor_user_id="carol")
    with pytest.raises(UnauthorizedError):
        svc.get_assigned_recipient_wishlist(
            ex.exchange_id, actor_user_id="carol"
        )


def test_dropout_before_draw_rejected(env):
    from services import NoActiveGenerationError

    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-nodraw", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    with pytest.raises(NoActiveGenerationError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="org"
        )


# --- privacy / integrity -----------------------------------------------------------


def test_result_contains_no_mapping(env):
    ex, _ = _approval_scenario(env)
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert not hasattr(result, "mapping")
    assert not hasattr(result, "assignments")
    # Participant-safe outcome: status + generation ONLY — no recovery
    # diagnostics of any kind.
    assert set(type(result).__dataclass_fields__) == {"status", "generation"}


def test_orphaned_generation_blocks_activation(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # simulate an orphan occupying the next generation number
    participants = env["participants"].list_by_exchange(ex.exchange_id)
    ids = sorted(p.participant_id for p in participants
                 if p.participation_status is ParticipantStatus.JOINED)
    env["assignments"].replace_generation(
        ex.exchange_id, 2,
        [
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[0],
                       recipient_id=ids[1], generation=2, created_at=NOW),
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[1],
                       recipient_id=ids[0], generation=2, created_at=NOW),
        ],
    )
    with pytest.raises(OrphanedGenerationError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    assert active_gen(env, ex) == 1


def test_gift_metadata_drives_approval(env):
    # Same topology WITHOUT the personalized purchased gift -> no
    # approval (6 participants keep privacy below HIGH).
    ex = drawn(env, users=SIX)
    for u in SIX:
        gift(env, ex, pid(env, ex, u), status=GiftStatus.NOT_STARTED)
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.SUCCESS


# --- assignment-read validity after dropout ---------------------------------------


def _reads_blocked(env, ex, user):
    asvc = env["assignment_service"]
    for call in (
        lambda: asvc.get_my_assignment(ex.exchange_id, actor_user_id=user),
        lambda: asvc.get_assigned_recipient_wishlist(
            ex.exchange_id, actor_user_id=user
        ),
    ):
        with pytest.raises(AssignmentsUnavailableError):
            call()


def test_reads_work_before_dropout(env):
    ex = drawn(env, users=SIX)
    for u in SIX:
        gift(env, ex, pid(env, ex, u), status=GiftStatus.NOT_STARTED)
    asvc = env["assignment_service"]
    for u in SIX:
        assert asvc.get_my_assignment(
            ex.exchange_id, actor_user_id=u
        ) is not None


def test_pending_approval_blocks_remaining_reads(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    _reads_blocked(env, ex, "alice")
    _reads_blocked(env, ex, "bob")


def test_rejected_proposal_keeps_reads_blocked(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    _reads_blocked(env, ex, "alice")


def test_no_valid_plan_keeps_reads_blocked(env):
    ex = drawn(env, users=("alice", "bob", "carol", "dave"))
    pa = pid(env, ex, "alice")
    pb = pid(env, ex, "bob")
    # Restrictions post-dating the draw are now service-blocked; inject
    # them at repository level to simulate inconsistent legacy state.
    env["restrictions"].add(
        Restriction(exchange_id=ex.exchange_id, giver_id=pa, recipient_id=pb)
    )
    env["restrictions"].add(
        Restriction(exchange_id=ex.exchange_id, giver_id=pb, recipient_id=pa)
    )
    env["participants"].update_status(
        ex.exchange_id, pid(env, ex, "dave"), ParticipantStatus.DROPPED_OUT
    )
    _reads_blocked(env, ex, "alice")


def test_failed_recovery_keeps_reads_blocked(env, monkeypatch):
    from recovery.recovery_engine import _RecoveryFailed

    ex = drawn(env, users=SIX)
    failed = RecoveryResult(
        status=RecoveryStatus.FAILED,
        generation=2,
        privacy_risk=PrivacyRisk.LOW,
        purchase_disruption=PurchaseDisruption.NONE,
        changed_count=0,
        gift_issues=["search failed"],
        privacy_exceptions=[],
        requires_organizer_approval=False,
    )

    def boom(**kwargs):
        raise _RecoveryFailed(failed)

    monkeypatch.setattr(
        "services.recovery_service.plan_recovery", boom
    )
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.FAILED
    _reads_blocked(env, ex, "alice")


def test_reads_work_after_activation(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    asvc = env["assignment_service"]
    for u in ("alice", "bob"):
        mine = asvc.get_my_assignment(
            ex.exchange_id, actor_user_id=u
        )
        assert mine is not None and mine.generation == 2


def test_unactivated_generation_not_a_fallback(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # even if a gen-2 were stored, reads must not use it while gen-1
    # is active AND roster-inconsistent -> blocked, not fallback
    participants = env["participants"].list_by_exchange(ex.exchange_id)
    ids = sorted(
        p.participant_id for p in participants
        if p.participation_status is ParticipantStatus.JOINED
    )
    env["assignments"].replace_generation(
        ex.exchange_id, 2,
        [
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[0],
                       recipient_id=ids[1], generation=2, created_at=NOW),
            Assignment(exchange_id=ex.exchange_id, giver_id=ids[1],
                       recipient_id=ids[0], generation=2, created_at=NOW),
        ],
    )
    _reads_blocked(env, ex, "alice")


def test_recipient_set_mismatch_rejected(env, monkeypatch):
    ex = drawn(env)
    # tamper: same givers as roster, but recipient set differs
    stored = env["assignments"].get_generation(ex.exchange_id, 1)
    tampered = tuple(
        Assignment(
            exchange_id=a.exchange_id, giver_id=a.giver_id,
            recipient_id="nonexistent-" + a.recipient_id,
            generation=a.generation, created_at=a.created_at,
        )
        for a in stored
    )
    monkeypatch.setattr(
        env["assignments"], "get_generation",
        lambda *a, **k: tampered,
    )
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )


def test_unavailable_error_leaks_no_ids(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    with pytest.raises(AssignmentsUnavailableError) as excinfo:
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )
    msg = str(excinfo.value)
    for p in env["participants"].list_by_exchange(ex.exchange_id):
        assert p.participant_id not in msg
        assert p.user_id not in msg


def test_retry_recovery_engine_failure_is_safe(env):
    from services import RecoveryComputationError

    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    # corrupt the active generation pointer: store a gen covering
    # unrelated ids and activate it -> engine validation must fail
    # safely, not leak internals.
    env["assignments"].replace_generation(
        ex.exchange_id, 3,
        [
            Assignment(exchange_id=ex.exchange_id, giver_id="x1",
                       recipient_id="x2", generation=3, created_at=NOW),
            Assignment(exchange_id=ex.exchange_id, giver_id="x2",
                       recipient_id="x1", generation=3, created_at=NOW),
        ],
    )
    cur = env["exchanges"].get(ex.exchange_id)
    env["exchanges"].update(
        replace(cur, active_generation=3, version=cur.version + 1)
    )
    carol_pid = pid(env, ex, "carol")
    with pytest.raises(RecoveryComputationError):
        env["recovery_service"].retry_recovery(
            ex.exchange_id, actor_user_id="org",
            participant_id=carol_pid,
        )
# --- proposal persistence --------------------------------------------------------


def _second_service(env):
    """A new RecoveryService sharing the same repositories — simulates
    a fresh Lambda execution environment."""
    return RecoveryService(
        exchanges=env["exchanges"],
        participants=env["participants"],
        restrictions=env["restrictions"],
        assignments=env["assignments"],
        wishlists=env["wishlists"],
        gifts=env["gifts"],
        proposals=env["proposals"],
    )


def test_proposal_persisted_in_repository(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    pending = env["proposals"].get_pending(ex.exchange_id)
    assert pending.status is RecoveryProposalStatus.PENDING
    assert pending.attempt == 1
    assert pending.dropped_participant_id == pid(env, ex, "carol")


def test_new_service_instance_sees_pending_proposal(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    fresh = _second_service(env)
    result = fresh.approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert result.generation == 2
    assert active_gen(env, ex) == 2
    # pending pointer cleared; proposal is terminal history
    assert env["proposals"].list_history(ex.exchange_id)[0].status is (
        RecoveryProposalStatus.ACTIVATED
    )


def test_new_service_instance_rejects_pending_proposal(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    _second_service(env).reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert active_gen(env, ex) == 1
    assert env["proposals"].list_history(ex.exchange_id)[0].status is (
        RecoveryProposalStatus.REJECTED
    )


def test_new_service_instance_retries_pending_block(env):
    """A fresh instance still sees the pending proposal and refuses a
    second dropout until it is resolved."""
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    fresh = _second_service(env)
    with pytest.raises(RecoveryPendingError):
        fresh.request_dropout(ex.exchange_id, actor_user_id="bob")
# --- atomic dropout via UnitOfWork ----------------------------------------------


def _uow_service(env):
    uow = InMemoryUnitOfWork(
        exchanges=env["exchanges"],
        participants=env["participants"],
        restrictions=env["restrictions"],
        wishlists=env["wishlists"],
        assignments=env["assignments"],
        gifts=env["gifts"],
        proposals=env["proposals"],
    )
    return RecoveryService(
        exchanges=env["exchanges"],
        participants=env["participants"],
        restrictions=env["restrictions"],
        assignments=env["assignments"],
        wishlists=env["wishlists"],
        gifts=env["gifts"],
        proposals=env["proposals"],
        unit_of_work=uow,
    )


def test_uow_dropout_with_approval_commits_together(env):
    ex, _ = _approval_scenario(env)
    result = _uow_service(env).request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    dropped = [
        p for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == "carol"
    ][0]
    assert dropped.participation_status is ParticipantStatus.DROPPED_OUT
    assert env["proposals"].get_pending(ex.exchange_id).status is (
        RecoveryProposalStatus.PENDING
    )
    assert env["exchanges"].get(ex.exchange_id).roster_version == 1


def test_uow_dropout_without_approval_activates_and_bumps(env):
    ex = drawn(env, users=SIX)
    for u in SIX:
        gift(env, ex, pid(env, ex, u))
    result = _uow_service(env).request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.SUCCESS
    refreshed = env["exchanges"].get(ex.exchange_id)
    assert refreshed.active_generation == result.generation
    assert refreshed.roster_version == 1


# --- roster_version on proposals (6F.4a) ---------------------------------------


def test_dropout_proposal_records_post_dropout_roster_version(env):
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    pending = env["proposals"].get_pending(ex.exchange_id)
    # fixture services have no UoW so roster_version stays 0; the
    # proposal must record the post-dropout revision (0 + 1).
    assert pending.roster_version == 1
    assert env["proposals"].list_history(ex.exchange_id)[0].roster_version == 1


def test_legacy_proposal_without_roster_version_deserializes(env):
    from models import RecoveryProposal
    ex, _ = _approval_scenario(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    pending = env["proposals"].get_pending(ex.exchange_id)
    data = pending.to_dict()
    assert data["roster_version"] == 1
    del data["roster_version"]  # simulate a legacy record
    legacy = RecoveryProposal.from_dict(data)
    assert legacy.roster_version is None


# --- atomic approval / rejection / retry via UnitOfWork (6F.4c) -----------------


def test_uow_approve_activates_and_resolves_proposal(env):
    ex, _ = _approval_scenario(env)
    svc = _uow_service(env)
    svc.request_dropout(ex.exchange_id, actor_user_id="carol")
    result = svc.approve_recovery(ex.exchange_id, actor_user_id="org")
    assert result.status is RecoveryStatus.SUCCESS
    refreshed = env["exchanges"].get(ex.exchange_id)
    assert refreshed.active_generation == result.generation == 2
    history = env["proposals"].list_history(ex.exchange_id)
    assert [h.status for h in history] == [
        RecoveryProposalStatus.ACTIVATED
    ]
    with pytest.raises(NotFoundError):
        env["proposals"].get_pending(ex.exchange_id)


def test_uow_reject_clears_pending_pointer(env):
    ex, _ = _approval_scenario(env)
    svc = _uow_service(env)
    svc.request_dropout(ex.exchange_id, actor_user_id="carol")
    svc.reject_recovery(ex.exchange_id, actor_user_id="org")
    history = env["proposals"].list_history(ex.exchange_id)
    assert [h.status for h in history] == [RecoveryProposalStatus.REJECTED]
    assert active_gen(env, ex) == 1
    with pytest.raises(NoPendingRecoveryError):
        svc.approve_recovery(ex.exchange_id, actor_user_id="org")


def test_uow_retry_claims_next_attempt_then_approves(env):
    ex, _ = _approval_scenario(env)
    svc = _uow_service(env)
    svc.request_dropout(ex.exchange_id, actor_user_id="carol")
    svc.reject_recovery(ex.exchange_id, actor_user_id="org")
    carol_pid = pid(env, ex, "carol")
    result = svc.retry_recovery(
        ex.exchange_id, actor_user_id="org", participant_id=carol_pid
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    pending = env["proposals"].get_pending(ex.exchange_id)
    assert pending.proposal_id == "r0002"
    assert pending.attempt == 2
    svc.approve_recovery(ex.exchange_id, actor_user_id="org")
    assert active_gen(env, ex) == 2
    assert [h.status for h in env["proposals"].list_history(
        ex.exchange_id
    )] == [
        RecoveryProposalStatus.REJECTED,
        RecoveryProposalStatus.ACTIVATED,
    ]


def test_uow_approve_fails_on_roster_version_drift(env, monkeypatch):
    """A roster_version change landing between the service's reads and
    the commit fails the exchange CAS — approval is rejected and the
    proposal stays PENDING. (In-memory commit is sequential, so the
    generation write may already be applied — the documented orphan
    window; the exchange and proposal must remain untouched.)"""
    ex, _ = _approval_scenario(env)
    svc = _uow_service(env)
    svc.request_dropout(ex.exchange_id, actor_user_id="carol")
    original = env["assignments"].list_generations

    def spy(exchange_id):
        cur = env["exchanges"].get(exchange_id)
        env["exchanges"].update(
            replace(cur, roster_version=cur.roster_version + 5),
            expected_version=cur.version,
        )
        return original(exchange_id)

    monkeypatch.setattr(env["assignments"], "list_generations", spy)
    with pytest.raises(ConcurrentModificationError):
        svc.approve_recovery(ex.exchange_id, actor_user_id="org")
    refreshed = env["exchanges"].get(ex.exchange_id)
    assert refreshed.active_generation == 1
    assert refreshed.version == ex.version
    pending = env["proposals"].get_pending(ex.exchange_id)
    assert pending.status is RecoveryProposalStatus.PENDING


def test_uow_approve_fails_when_dropped_status_changed(env, monkeypatch):
    """The buffered participant-status check runs before any buffered
    write is applied: if the dropped participant is no longer
    DROPPED_OUT at commit time, the whole approval is rejected and
    NOTHING is persisted — not even the generation."""
    ex, _ = _approval_scenario(env)
    svc = _uow_service(env)
    svc.request_dropout(ex.exchange_id, actor_user_id="carol")
    carol_pid = pid(env, ex, "carol")
    original = env["assignments"].list_generations

    def spy(exchange_id):
        env["participants"].update_status(
            exchange_id, carol_pid, ParticipantStatus.JOINED
        )
        return original(exchange_id)

    monkeypatch.setattr(env["assignments"], "list_generations", spy)
    with pytest.raises(ConcurrentModificationError):
        svc.approve_recovery(ex.exchange_id, actor_user_id="org")
    assert active_gen(env, ex) == 1
    assert env["assignments"].list_generations(ex.exchange_id) == (1,)
    pending = env["proposals"].get_pending(ex.exchange_id)
    assert pending.status is RecoveryProposalStatus.PENDING


def test_gift_progress_written_via_gift_service_drives_recovery(env):
    """Integration: progress persisted through GiftService.update (the
    real HTTP-path write) is consumed by plan_recovery's
    purchase_disruption evaluation — not just repo-seeded fixtures."""
    from services import GiftService

    ex = drawn(env)  # alice, bob, carol
    gift_service = GiftService(
        exchanges=env["exchanges"],
        participants=env["participants"],
        assignments=env["assignment_service"],
        gifts=env["gifts"],
    )
    # Alice marks her gift purchased + personalized via the service.
    progress = gift_service.update_my_gift_progress(
        ex.exchange_id, actor_user_id="alice",
        status=GiftStatus.PURCHASED, personalized=True,
    )
    # Stored under her participant_id — the same key recovery reads.
    assert progress.giver_id == pid(env, ex, "alice")

    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # The personalized purchased gift forces organizer approval —
    # identical outcome to the repo-seeded _approval_scenario.
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    # Diagnostics remain organizer-only — read them from the pending
    # proposal, never from the participant outcome.
    pending = env["proposals"].get_pending(ex.exchange_id)
    assert pending.result.requires_organizer_approval is True
    assert pending.result.purchase_disruption.value in (
        "low", "medium", "high",
    )

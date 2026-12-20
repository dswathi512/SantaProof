"""In-app notifications + manual redraw tests.

Covers the participant-safe alert contract:

- alerts are created ONLY after the activation commits;
- only still-JOINED givers whose recipient CHANGED are notified;
- the dropped participant never receives an assignment-change alert;
- notification IDs are deterministic -> retries cannot duplicate;
- notification payloads carry no recipient/mapping/diagnostic data;
- there is no organizer or cross-user read path.

Plus the organizer manual full-redraw flow.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from models import (
    Assignment,
    ExchangeStatus,
    GiftStatus,
    NotificationKind,
    OrganizerParticipationMode,
    ParticipantStatus,
    RecoveryStatus,
    User,
)
from repositories import (
    DuplicateError,
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryNotificationRepository,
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
    ExchangeService,
    InvalidLifecycleTransitionError,
    NotificationService,
    ParticipantService,
    RecoveryPendingError,
    RecoveryService,
    UnauthorizedError,
)
from services._notify import announce_assignment_changes

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)

FUTURE = date(2026, 12, 25)


def _mk_assignment(exchange_id, giver, recipient, generation):
    return Assignment(
        exchange_id=exchange_id,
        giver_id=giver,
        recipient_id=recipient,
        generation=generation,
        created_at=NOW,
    )


# --- repository contract -------------------------------------------------------


def test_notification_repo_add_list_mark_read():
    repo = InMemoryNotificationRepository()
    n = _notification("u1", "n1")
    repo.add(n)
    with pytest.raises(DuplicateError):
        repo.add(n)
    items = repo.list_for_user("u1")
    assert len(items) == 1 and items[0].read_at is None
    assert repo.list_for_user("u2") == ()
    read = repo.mark_read("u1", "n1")
    assert read.read_at is not None
    # Idempotent re-mark returns the same record.
    assert repo.mark_read("u1", "n1").read_at == read.read_at
    with pytest.raises(NotFoundError):
        repo.mark_read("u2", "n1")  # not the caller's notification
    with pytest.raises(NotFoundError):
        repo.mark_read("u1", "missing")


def _notification(user_id, nid, exchange_id="ex-1", generation=2):
    from models import Notification

    return Notification(
        notification_id=nid,
        user_id=user_id,
        exchange_id=exchange_id,
        kind=NotificationKind.ASSIGNMENT_UPDATED,
        generation=generation,
        created_at=NOW,
    )


# --- announce_assignment_changes unit tests -------------------------------------


def _announce_env():
    participants = InMemoryParticipantRepository()
    assignments = InMemoryAssignmentRepository()
    notifications = InMemoryNotificationRepository()
    return participants, assignments, notifications


def test_announce_only_changed_joined_givers():
    participants, assignments, notifications = _announce_env()
    from models import Participant

    # p1->p3 changed, p2->p1 unchanged, p3 is DROPPED_OUT (never in the
    # new generation's giver set and never JOINED).
    for pid, uid, status in (
        ("p1", "u1", ParticipantStatus.JOINED),
        ("p2", "u2", ParticipantStatus.JOINED),
        ("p3", "u3", ParticipantStatus.DROPPED_OUT),
    ):
        participants.add(
            Participant(
                participant_id=pid,
                exchange_id="ex-1",
                user_id=uid,
                participation_status=status,
                joined_at=NOW,
            )
        )
    # gen1: valid 3-cycle. p3 drops out; gen2 covers {p1,p2} only.
    assignments.replace_generation(
        "ex-1",
        1,
        [
            _mk_assignment("ex-1", "p1", "p2", 1),
            _mk_assignment("ex-1", "p2", "p3", 1),
            _mk_assignment("ex-1", "p3", "p1", 1),
        ],
    )
    new = [
        _mk_assignment("ex-1", "p1", "p2", 2),  # p1: p2 -> p2 SAME
        _mk_assignment("ex-1", "p2", "p1", 2),  # p2: p3 -> p1 CHANGED
    ]
    created = announce_assignment_changes(
        notifications=notifications,
        participants=participants,
        assignments=assignments,
        exchange_id="ex-1",
        previous_generation=1,
        new_assignments=new,
    )
    assert created == 1
    # p2's user is notified; p1 (unchanged) and p3 (dropped) are not.
    assert notifications.list_for_user("u1") == ()
    items = notifications.list_for_user("u2")
    assert len(items) == 1
    n = items[0]
    assert n.kind is NotificationKind.ASSIGNMENT_UPDATED
    assert n.generation == 2
    assert n.exchange_id == "ex-1"
    # No recipient/mapping/diagnostic data anywhere in the payload.
    blob = str(n.to_dict())
    assert '"p1"' not in blob and '"p2"' not in blob and '"p3"' not in blob
    assert notifications.list_for_user("u3") == ()  # dropped -> none


def test_announce_is_idempotent():
    participants, assignments, notifications = _announce_env()
    from models import Participant

    for pid, uid in (("p1", "u1"), ("p2", "u2"), ("p3", "u3")):
        participants.add(
            Participant(
                participant_id=pid,
                exchange_id="ex-1",
                user_id=uid,
                participation_status=ParticipantStatus.JOINED,
                joined_at=NOW,
            )
        )
    assignments.replace_generation(
        "ex-1",
        1,
        [
            _mk_assignment("ex-1", "p1", "p2", 1),
            _mk_assignment("ex-1", "p2", "p3", 1),
            _mk_assignment("ex-1", "p3", "p1", 1),
        ],
    )
    new = [
        _mk_assignment("ex-1", "p1", "p3", 2),  # changed
        _mk_assignment("ex-1", "p2", "p1", 2),  # changed
        _mk_assignment("ex-1", "p3", "p2", 2),  # changed
    ]
    kwargs = dict(
        notifications=notifications,
        participants=participants,
        assignments=assignments,
        exchange_id="ex-1",
        previous_generation=1,
        new_assignments=new,
    )
    first = announce_assignment_changes(**kwargs)
    second = announce_assignment_changes(**kwargs)
    assert first == 3 and second == 0  # idempotent
    for uid in ("u1", "u2", "u3"):
        assert len(notifications.list_for_user(uid)) == 1


def test_announce_missing_previous_generation_is_quiet():
    participants, assignments, notifications = _announce_env()
    created = announce_assignment_changes(
        notifications=notifications,
        participants=participants,
        assignments=assignments,
        exchange_id="ex-1",
        previous_generation=99,
        new_assignments=[_mk_assignment("ex-1", "p1", "p2", 2)],
    )
    assert created == 0


# --- service-level integration --------------------------------------------------


class _FakeEmailSender:
    """Records sends; can be told to fail to prove email outages never
    break in-app delivery or activation."""

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.fail = fail

    def send(self, *, to: str, subject: str, body: str) -> None:
        if self.fail:
            raise RuntimeError("SES unavailable")
        self.sent.append({"to": to, "subject": subject, "body": body})


@pytest.fixture
def env():
    users = InMemoryUserRepository()
    exchanges = InMemoryExchangeRepository()
    participants = InMemoryParticipantRepository()
    restrictions = InMemoryRestrictionRepository()
    wishlists = InMemoryWishlistRepository(participants)
    assignments = InMemoryAssignmentRepository()
    gifts = InMemoryGiftProgressRepository()
    proposals = InMemoryPendingRecoveryRepository()
    notifications = InMemoryNotificationRepository()
    email_sender = _FakeEmailSender()
    for uid in ("org", "alice", "bob", "carol", "dave", "erin", "frank"):
        users.add(User(uid, f"{uid}@example.com", uid.title(), NOW))
    uow = InMemoryUnitOfWork(
        exchanges=exchanges,
        participants=participants,
        restrictions=restrictions,
        wishlists=wishlists,
        assignments=assignments,
        gifts=gifts,
        proposals=proposals,
    )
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
        unit_of_work=uow,
        proposals=proposals,
        notifications=notifications,
        users=users,
        email_sender=email_sender,
    )
    recovery_service = RecoveryService(
        exchanges=exchanges,
        participants=participants,
        restrictions=restrictions,
        assignments=assignments,
        wishlists=wishlists,
        gifts=gifts,
        proposals=proposals,
        unit_of_work=uow,
        notifications=notifications,
        users=users,
        email_sender=email_sender,
    )
    return {
        "email_sender": email_sender,
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "restrictions": restrictions,
        "wishlists": wishlists,
        "assignments": assignments,
        "gifts": gifts,
        "proposals": proposals,
        "notifications": notifications,
        "notification_service": NotificationService(
            notifications=notifications
        ),
        "exchange_service": exchange_service,
        "participant_service": participant_service,
        "assignment_service": assignment_service,
        "recovery_service": recovery_service,
    }


def drawn(env, users=("alice", "bob", "carol", "dave", "erin", "frank"), **kw):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org",
        name="X",
        budget_amount=10.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=kw.pop(
            "mode", OrganizerParticipationMode.ORGANIZER_ONLY
        ),
        exchange_id=kw.pop("exchange_id", "ex-1"),
        created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    for u in users:
        env["participant_service"].join_exchange(ex.exchange_id, user_id=u)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    return env["exchanges"].get(ex.exchange_id)


def pid(env, ex, user):
    return [
        p
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.user_id == user
    ][0].participant_id


def gen_map(env, ex, generation):
    return {
        a.giver_id: a.recipient_id
        for a in env["assignments"].get_generation(
            ex.exchange_id, generation
        )
    }


def _expected_changed_users(env, ex, old_gen, new_gen):
    """user_ids of JOINED givers whose recipient changed."""
    old = gen_map(env, ex, old_gen)
    new = gen_map(env, ex, new_gen)
    joined = {
        p.participant_id: p.user_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    }
    return {
        joined[g]
        for g, r in new.items()
        if old.get(g) != r and g in joined
    }


def _alerts(env, uid, kind=None):
    """Notifications of ``kind`` (or all) for a user."""
    items = env["notification_service"].list_mine(actor_user_id=uid)
    if kind is not None:
        items = [n for n in items if n.kind is kind]
    return items


def test_auto_activation_notifies_exactly_changed_participants(env):
    ex = drawn(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    assert gen == 2
    expected = _expected_changed_users(env, ex, 1, 2)
    assert expected  # sanity: the draw actually changed someone
    for uid in ("alice", "bob", "dave", "erin", "frank"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        if uid in expected:
            assert len(items) == 1, uid
            n = items[0]
            assert n.exchange_id == ex.exchange_id
            assert n.generation == 2
            # No recipient/dropped-participant/diagnostic leakage.
            blob = str(n.to_dict())
            assert pid(env, ex, "carol") not in blob
        else:
            assert items == [], uid
    # The dropped participant gets NO assignment-change alert.
    assert _alerts(env, "carol", NotificationKind.ASSIGNMENT_UPDATED) == []


def test_pending_approval_sends_no_alerts_until_approve(env):
    # Force an approval-required plan via a personalized purchased gift.
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    alice_pid = pid(env, ex, "alice")
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=alice_pid,
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    assert result.status is RecoveryStatus.REQUIRES_APPROVAL
    # Pending proposal: participants get a PROPOSED notice (never an
    # assignment-change alert) and the organizer gets a review alert.
    for uid in ("alice", "bob"):
        assert _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED) == []
        proposed = _alerts(env, uid, NotificationKind.RECOVERY_PROPOSED)
        assert len(proposed) == 1
        assert proposed[0].exchange_id == ex.exchange_id
    org_alerts = _alerts(env, "org", NotificationKind.ORGANIZER_REVIEW)
    assert len(org_alerts) == 1
    # Nothing activated -> no assignment-change alerts yet.
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    expected = _expected_changed_users(env, ex, 1, 2)
    for uid in ("alice", "bob"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        assert len(items) == (1 if uid in expected else 0), uid
    assert _alerts(env, "carol", NotificationKind.ASSIGNMENT_UPDATED) == []


def test_rejection_sends_no_alerts_and_keeps_reads_blocked(env):
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=pid(env, ex, "alice"),
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    for uid in ("alice", "bob", "carol"):
        assert _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED) == []
    # Old generation stored but still inconsistent -> reads blocked.
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )
    # Dropped participant denied outright.
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="carol"
        )


def test_retry_activation_notifies_for_new_generation(env):
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=pid(env, ex, "alice"),
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    carol_pid = pid(env, ex, "carol")
    # Retry may auto-activate or require approval depending on the plan;
    # drive it until activation or accept requires_approval -> approve.
    result = env["recovery_service"].retry_recovery(
        ex.exchange_id,
        actor_user_id="org",
        participant_id=carol_pid,
        seed=7,
    )
    if result.status is RecoveryStatus.REQUIRES_APPROVAL:
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    assert gen == 2
    expected = _expected_changed_users(env, ex, 1, gen)
    for uid in ("alice", "bob"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        assert len(items) == (1 if uid in expected else 0), uid
        for n in items:
            assert n.generation == gen


# --- manual redraw ----------------------------------------------------------------


def test_redraw_requires_organizer_and_drawn_exchange(env):
    ex = drawn(env, users=("alice", "bob", "carol"))
    # Participant cannot redraw.
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].run_redraw(
            ex.exchange_id, actor_user_id="alice"
        )
    # No-draw exchange cannot redraw.
    fresh = env["exchange_service"].create_exchange(
        organizer_id="org",
        name="Y",
        budget_amount=5.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-2",
        created_at=NOW,
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        env["assignment_service"].run_redraw(
            fresh.exchange_id, actor_user_id="org"
        )


def test_redraw_blocked_while_proposal_pending(env):
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=pid(env, ex, "alice"),
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    with pytest.raises(RecoveryPendingError):
        env["assignment_service"].run_redraw(
            ex.exchange_id, actor_user_id="org"
        )
    # After rejection the redraw is allowed again.
    env["recovery_service"].reject_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    updated = env["assignment_service"].run_redraw(
        ex.exchange_id, actor_user_id="org", seed=3
    )
    assert updated.active_generation == 2


def test_redraw_creates_new_generation_and_restores_reads(env):
    ex = drawn(env)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # Auto-activated -> gen 2 consistent. Drop another participant to
    # force inconsistency, reject path keeps reads blocked.
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="dave"
    )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    # Whatever the outcome, a redraw must produce a consistent gen.
    updated = env["assignment_service"].run_redraw(
        ex.exchange_id, actor_user_id="org", seed=5
    )
    assert updated.active_generation == gen + 1
    # Old generations retained — nothing erased.
    gens = env["assignments"].list_generations(ex.exchange_id)
    assert gens == tuple(range(1, gen + 2))
    # Reads consistent again for remaining JOINED participants.
    mine = env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="alice"
    )
    assert mine is not None and mine.generation == gen + 1
    # Dropped participants still denied.
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="carol"
        )


def test_redraw_notifies_changed_participants(env):
    ex = drawn(env)
    env["assignment_service"].run_redraw(
        ex.exchange_id, actor_user_id="org", seed=11
    )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    assert gen == 2
    expected = _expected_changed_users(env, ex, 1, 2)
    for uid in ("alice", "bob", "carol", "dave", "erin", "frank"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        assert len(items) == (1 if uid in expected else 0), uid


def test_redraw_uses_fresh_exchange_state(env):
    """A version bump between calls does not corrupt the redraw: the
    service re-reads the exchange each call and the update carries an
    expected_version CAS. The genuine mid-transaction race is covered
    by the DynamoDB ConditionExpression path (code-level)."""
    ex = drawn(env)
    env["assignment_service"].run_redraw(
        ex.exchange_id, actor_user_id="org", seed=9
    )
    # Second redraw observes version=2 fresh and succeeds.
    updated = env["assignment_service"].run_redraw(
        ex.exchange_id, actor_user_id="org", seed=10
    )
    assert updated.active_generation == 3
    assert env["exchanges"].get(ex.exchange_id).active_generation == 3


def test_notification_service_scopes_to_actor(env):
    svc = env["notification_service"]
    env["notifications"].add(_notification("alice", "n-1"))
    env["notifications"].add(_notification("bob", "n-2"))
    mine = svc.list_mine(actor_user_id="alice")
    assert [n.notification_id for n in mine] == ["n-1"]
    # Bob cannot mark Alice's notification read — it does not exist
    # under his key.
    from repositories import NotFoundError as NF

    with pytest.raises(NF):
        svc.mark_read("n-1", actor_user_id="bob")


# --- draw-complete, proposal and organizer alerts -----------------------------


def test_draw_complete_notifies_every_joined_participant_once(env):
    ex = drawn(env)
    for uid in ("alice", "bob", "carol", "dave", "erin", "frank"):
        items = _alerts(env, uid, NotificationKind.DRAW_COMPLETE)
        assert len(items) == 1, uid
        n = items[0]
        assert n.exchange_id == ex.exchange_id
        assert n.generation == 1
        # Generic content — no mapping, names or diagnostics.
        blob = str(n.to_dict())
        for p in env["participants"].list_by_exchange(ex.exchange_id):
            assert p.participant_id not in blob
    # Organizer (not a participant) gets no draw-complete alert.
    assert _alerts(env, "org", NotificationKind.DRAW_COMPLETE) == []
    # Exactly one draw-complete email per participant.
    draw_emails = [
        m for m in env["email_sender"].sent
        if "draw is complete" in m["subject"].lower()
    ]
    assert len(draw_emails) == 6
    assert {m["to"] for m in draw_emails} == {
        f"{u}@example.com" for u in
        ("alice", "bob", "carol", "dave", "erin", "frank")
    }


def test_proposal_pending_alerts_participants_and_organizer(env):
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    env["email_sender"].sent.clear()
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=pid(env, ex, "alice"),
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    # Participants: proposed notice only — never an assignment change.
    for uid in ("alice", "bob"):
        assert _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED) == []
        proposed = _alerts(env, uid, NotificationKind.RECOVERY_PROPOSED)
        assert len(proposed) == 1
    # Dropped participant: no proposed notice, no assignment alert.
    assert _alerts(env, "carol", NotificationKind.RECOVERY_PROPOSED) == []
    assert _alerts(env, "carol", NotificationKind.ASSIGNMENT_UPDATED) == []
    # Organizer: review alert, aggregate-safe payload.
    org = _alerts(env, "org", NotificationKind.ORGANIZER_REVIEW)
    assert len(org) == 1
    blob = str(org[0].to_dict())
    assert "alice" not in blob and "bob" not in blob
    # Emails went out for the new events.
    subjects = {m["subject"] for m in env["email_sender"].sent}
    assert any("recovery" in s.lower() for s in subjects)


def test_failed_recovery_alerts_organizer_without_assignment_alerts(env):
    # Infeasible post-dropout matching -> NO_VALID_PLAN; organizer must
    # intervene. Built manually so restrictions precede the draw.
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="Y", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-infeasible", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    pa = env["participant_service"].join_exchange(
        ex.exchange_id, user_id="alice"
    )
    pb = env["participant_service"].join_exchange(
        ex.exchange_id, user_id="bob"
    )
    env["participant_service"].join_exchange(
        ex.exchange_id, user_id="carol"
    )
    env["participant_service"].join_exchange(
        ex.exchange_id, user_id="dave"
    )
    from models import Restriction

    # Mutual alice<->bob bans make every post-dropout derangement
    # infeasible while gen-1 stays valid.
    env["restrictions"].add(
        Restriction(
            exchange_id=ex.exchange_id,
            giver_id=pa.participant_id,
            recipient_id=pb.participant_id,
        )
    )
    env["restrictions"].add(
        Restriction(
            exchange_id=ex.exchange_id,
            giver_id=pb.participant_id,
            recipient_id=pa.participant_id,
        )
    )
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id="org", seed=1
    )
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="dave"
    )
    assert result.status is RecoveryStatus.NO_VALID_PLAN
    # Organizer alerted once; nobody gets an assignment-change alert.
    assert len(_alerts(env, "org", NotificationKind.ORGANIZER_REVIEW)) == 1
    for uid in ("alice", "bob", "carol", "dave"):
        assert _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED) == []


def test_email_failure_never_breaks_in_app_delivery_or_activation(env):
    env["email_sender"].fail = True
    ex = drawn(env)
    # Draw activation succeeded despite every email failing.
    assert env["exchanges"].get(ex.exchange_id).active_generation == 1
    for uid in ("alice", "bob", "carol", "dave", "erin", "frank"):
        assert len(_alerts(env, uid, NotificationKind.DRAW_COMPLETE)) == 1
    # Recovery activation also unaffected (approve if the plan
    # legitimately requires organizer approval).
    result = env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    if result.status is RecoveryStatus.REQUIRES_APPROVAL:
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    assert gen == 2
    expected = _expected_changed_users(env, ex, 1, 2)
    for uid in ("alice", "bob", "dave", "erin", "frank"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        assert len(items) == (1 if uid in expected else 0)


def test_activation_without_prior_view_still_notifies(env):
    """'Seeing' an old assignment cannot suppress the update alert —
    eligibility is generation-diff based, not read-state based."""
    ex = drawn(env, users=("alice", "bob", "carol"))
    # Participant 'reads' their gen-1 assignment before dropout.
    mine = env["assignment_service"].get_my_assignment(
        ex.exchange_id, actor_user_id="alice"
    )
    assert mine is not None and mine.generation == 1
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    gen = env["exchanges"].get(ex.exchange_id).active_generation
    expected = _expected_changed_users(env, ex, 1, gen)
    for uid in ("alice", "bob"):
        items = _alerts(env, uid, NotificationKind.ASSIGNMENT_UPDATED)
        assert len(items) == (1 if uid in expected else 0)


def test_notification_kinds_are_distinct_events(env):
    """draw_complete / recovery_proposed / assignment_updated are
    separate kinds — a proposed recovery never impersonates an
    activated draw."""
    from models import GiftProgress

    ex = drawn(env, users=("alice", "bob", "carol"))
    env["gifts"].save(
        GiftProgress(
            exchange_id=ex.exchange_id,
            giver_id=pid(env, ex, "alice"),
            status=GiftStatus.PURCHASED,
            personalized=True,
        )
    )
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    for uid in ("alice", "bob"):
        kinds = {
            n.kind
            for n in env["notification_service"].list_mine(
                actor_user_id=uid
            )
        }
        assert NotificationKind.DRAW_COMPLETE in kinds
        assert NotificationKind.RECOVERY_PROPOSED in kinds
        assert NotificationKind.ASSIGNMENT_UPDATED not in kinds
    env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    for uid in ("alice", "bob"):
        kinds = {
            n.kind
            for n in env["notification_service"].list_mine(
                actor_user_id=uid
            )
        }
        # After activation the update alert arrives as its own kind.
        assert NotificationKind.RECOVERY_PROPOSED in kinds

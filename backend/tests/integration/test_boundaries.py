"""Integration scenarios H–I: authorization/privacy boundaries and
concurrency/stale-state safeguards across the wired services."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from models import (
    Assignment,
    GiftStatus,
    ParticipantStatus,
    RecoveryStatus,
)
from repositories import VersionConflictError
from services import (
    AssignmentService,
    AssignmentsUnavailableError,
    ConcurrentModificationError,
    OrphanedGenerationError,
    RecoveryService,
    StaleProposalError,
    UnauthorizedError,
    WishlistService,
)

from .helpers import (
    active_generation,
    drawn_exchange,
    participant_id,
    set_gift,
    stored_generations,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


def _approval_pending(env, exchange_id="ex-h"):
    """Drawn 3-person exchange with a forced-approval dropout pending."""
    ex = drawn_exchange(env, ("alice", "bob", "carol"), exchange_id=exchange_id)
    set_gift(
        env, ex, "alice",
        status=GiftStatus.PURCHASED, personalized=True,
    )
    for u in ("bob", "carol"):
        set_gift(env, ex, u, status=GiftStatus.NOT_STARTED)
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="carol"
    )
    return ex


# === H. Authorization and privacy boundaries =====================================


def test_h_outsider_denied_everywhere(env):
    ex = drawn_exchange(env, ("alice", "bob", "carol"), exchange_id="ex-h1")
    with pytest.raises(UnauthorizedError):
        env["participant_service"].list_participants(
            ex.exchange_id, actor_user_id="dave"
        )
    with pytest.raises(UnauthorizedError):
        env["participant_service"].get_participant(
            ex.exchange_id,
            participant_id(env, ex, "alice"),
            actor_user_id="dave",
        )
    with pytest.raises(UnauthorizedError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="dave"
        )
    with pytest.raises(UnauthorizedError):
        env["wishlist_service"].get_my_wishlist(
            ex.exchange_id, actor_user_id="dave"
        )
    with pytest.raises(UnauthorizedError):
        env["recovery_service"].request_dropout(
            ex.exchange_id, actor_user_id="dave"
        )


def test_h_dropped_and_removed_lose_all_access(env):
    ex = drawn_exchange(env, ("alice", "bob", "carol", "dave"),
                        exchange_id="ex-h2")
    # drop alice via the controlled recovery path; bob's REMOVED state
    # is injected at repository level (post-draw service transitions
    # are prohibited — recovery is the only roster-change path).
    env["recovery_service"].request_dropout(
        ex.exchange_id, actor_user_id="alice"
    )
    env["participants"].update_status(
        ex.exchange_id, participant_id(env, ex, "bob"),
        ParticipantStatus.REMOVED,
    )
    for user in ("alice", "bob"):
        with pytest.raises(UnauthorizedError):
            env["assignment_service"].get_my_assignment(
                ex.exchange_id, actor_user_id=user
            )
        with pytest.raises(UnauthorizedError):
            env["wishlist_service"].get_my_wishlist(
                ex.exchange_id, actor_user_id=user
            )
        with pytest.raises(UnauthorizedError):
            env["participant_service"].list_participants(
                ex.exchange_id, actor_user_id=user
            )


def test_h_no_arbitrary_target_ids(env):
    import inspect

    for svc, methods in (
        (AssignmentService, ("get_my_assignment",
                             "get_assigned_recipient_wishlist")),
        (WishlistService, ("get_my_wishlist",
                           "create_or_update_wishlist",
                           "delete_my_wishlist")),
        (RecoveryService, ("request_dropout",)),
    ):
        for name in methods:
            params = inspect.signature(svc.__dict__[name]).parameters
            for forbidden in ("participant_id", "giver_id", "recipient_id",
                              "target_user_id"):
                assert forbidden not in params, (name, forbidden)


def test_h_public_results_carry_no_mapping(env):
    ex = _approval_pending(env, "ex-h3")
    # The only proposal accessor is the organizer-gated, metadata-only
    # get_proposal_status — it must never expose mappings or internals.
    public = {
        n for n in dir(env["recovery_service"]) if not n.startswith("_")
    }
    leaky = {
        n for n in public
        if ("pending" in n or "plan" in n or "mapping" in n)
        and n != "get_proposal_status"
    }
    assert not leaky
    # Participants and outsiders cannot read proposal state at all.
    for user in ("alice", "bob", "dave"):
        with pytest.raises(UnauthorizedError):
            env["recovery_service"].get_proposal_status(
                ex.exchange_id, actor_user_id=user
            )
    status = env["recovery_service"].get_proposal_status(
        ex.exchange_id, actor_user_id="org"
    )
    assert status["pending"] is not None

    def _keys(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                yield k
                yield from _keys(v)
        elif isinstance(obj, (list, tuple)):
            for v in obj:
                yield from _keys(v)

    # No structural field may carry the assignment mapping, plan
    # internals or roster signature — only lifecycle metadata and the
    # organizer-safe RecoveryResult.
    assert not (
        {"assignments", "mapping", "plan", "roster_signature"}
        & set(_keys(status))
    )
    blob = repr(status)
    for p in env["participants"].list_by_exchange(ex.exchange_id):
        # No user identifiers leak; participant ids appear only via the
        # roster-visible dropped_participant_id lifecycle field.
        assert p.user_id not in blob
    # approve returns safe result
    result = env["recovery_service"].approve_recovery(
        ex.exchange_id, actor_user_id="org"
    )
    assert result.status is RecoveryStatus.SUCCESS
    assert not hasattr(result, "mapping")
    assert not hasattr(result, "assignments")


def test_h_error_messages_leak_no_identifiers(env):
    ex = _approval_pending(env, "ex-h4")
    with pytest.raises(AssignmentsUnavailableError) as excinfo:
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )
    msg = str(excinfo.value)
    for p in env["participants"].list_by_exchange(ex.exchange_id):
        assert p.participant_id not in msg
        assert p.user_id not in msg


def test_h_organizer_cannot_read_wishlists(env):
    ex = drawn_exchange(env, ("alice", "bob", "carol"), exchange_id="ex-h5")
    # even though wishlists exist for participants, the organizer has
    # no service path to them
    with pytest.raises(UnauthorizedError):
        env["wishlist_service"].get_my_wishlist(
            ex.exchange_id, actor_user_id="org"
        )
    # and no bulk/list method exists on the service
    assert not hasattr(env["wishlist_service"], "list_wishlists")
    assert not hasattr(env["wishlist_service"], "get_wishlist")


# === I. Concurrency and stale-state ==============================================


def test_i_stale_version_conflict_rejected(env):
    ex = drawn_exchange(env, ("alice", "bob", "carol"), exchange_id="ex-i1")
    current = env["exchanges"].get(ex.exchange_id)
    # a writer holding the OLD version cannot overwrite newer state
    with pytest.raises(VersionConflictError):
        env["exchanges"].update(
            replace(current, name="Stale write", version=current.version + 1),
            expected_version=current.version - 1,
        )
    # correct token succeeds
    env["exchanges"].update(
        replace(current, name="Fresh write", version=current.version + 1),
        expected_version=current.version,
    )


def test_i_stale_proposal_after_gift_change(env):
    ex = _approval_pending(env, "ex-i2")
    # gift metadata changes while approval pending -> signature drift
    set_gift(
        env, ex, "bob",
        status=GiftStatus.PURCHASED, personalized=False,
        transferability=None,
    )
    with pytest.raises(StaleProposalError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    assert active_generation(env, ex) == 1


def test_i_stale_proposal_after_restriction_change(env):
    ex = _approval_pending(env, "ex-i3")
    # restrictions are fixed post-draw in practice, but the signature
    # must still catch drift: add one directly via the repository.
    from models import Restriction

    alice_pid = participant_id(env, ex, "alice")
    bob_pid = participant_id(env, ex, "bob")
    env["restrictions"].add(
        Restriction(
            exchange_id=ex.exchange_id,
            giver_id=alice_pid,
            recipient_id=bob_pid,
        )
    )
    with pytest.raises(StaleProposalError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )


def test_i_orphaned_generation_never_auto_activated(env):
    ex = _approval_pending(env, "ex-i4")
    # store an unactivated gen-2 manually -> approve must refuse to
    # silently overwrite it
    remaining = sorted(
        p.participant_id
        for p in env["participants"].list_by_exchange(ex.exchange_id)
        if p.participation_status is ParticipantStatus.JOINED
    )
    env["assignments"].replace_generation(
        ex.exchange_id, 2,
        [
            Assignment(exchange_id=ex.exchange_id, giver_id=remaining[0],
                       recipient_id=remaining[1], generation=2,
                       created_at=NOW),
            Assignment(exchange_id=ex.exchange_id, giver_id=remaining[1],
                       recipient_id=remaining[0], generation=2,
                       created_at=NOW),
        ],
    )
    with pytest.raises(OrphanedGenerationError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    assert active_generation(env, ex) == 1
    # reads remain blocked (roster still inconsistent with gen-1)
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )


def test_i_failed_activation_leaves_reads_blocked(env, monkeypatch):
    ex = _approval_pending(env, "ex-i5")

    def conflict(*args, **kwargs):
        raise VersionConflictError("simulated concurrent write")

    monkeypatch.setattr(env["exchanges"], "update", conflict)
    with pytest.raises(ConcurrentModificationError):
        env["recovery_service"].approve_recovery(
            ex.exchange_id, actor_user_id="org"
        )
    monkeypatch.undo()
    # gen-2 was persisted before the failed CAS -> orphan; active stays 1
    assert active_generation(env, ex) == 1
    assert stored_generations(env, ex) == (1, 2)
    # reads fail closed — never fall back to the orphaned generation
    with pytest.raises(AssignmentsUnavailableError):
        env["assignment_service"].get_my_assignment(
            ex.exchange_id, actor_user_id="alice"
        )

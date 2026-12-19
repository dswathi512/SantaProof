"""UnitOfWork contract tests — InMemoryUnitOfWork behavior."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from models import (
    Exchange,
    ExchangeStatus,
    Participant,
    ParticipantStatus,
)
from repositories import (
    ConsistencyError,
    DuplicateError,
    InMemoryAssignmentRepository,
    InMemoryExchangeRepository,
    InMemoryGiftProgressRepository,
    InMemoryParticipantRepository,
    InMemoryPendingRecoveryRepository,
    InMemoryRestrictionRepository,
    InMemoryUnitOfWork,
    InMemoryWishlistRepository,
    NotFoundError,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def env():
    participants = InMemoryParticipantRepository()
    repos = {
        "exchanges": InMemoryExchangeRepository(),
        "participants": participants,
        "restrictions": InMemoryRestrictionRepository(),
        "wishlists": InMemoryWishlistRepository(participants),
        "assignments": InMemoryAssignmentRepository(),
        "gifts": InMemoryGiftProgressRepository(),
        "proposals": InMemoryPendingRecoveryRepository(),
    }
    uow = InMemoryUnitOfWork(**repos)
    return repos, uow


def _exchange(eid="ex-1"):
    return Exchange(
        exchange_id=eid,
        organizer_id="org-1",
        name="X",
        budget_amount=50.0,
        currency="USD",
        exchange_date=date(2026, 12, 25),
        status=ExchangeStatus.DRAFT,
        version=1,
        created_at=NOW,
    )


def _participant(eid="ex-1", pid="p1", uid="u1"):
    return Participant(
        participant_id=pid,
        exchange_id=eid,
        user_id=uid,
        participation_status=ParticipantStatus.JOINED,
        joined_at=NOW,
    )


def test_commit_applies_multiple_operations(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.commit()
    assert repos["participants"].get("ex-1", "p1").user_id == "u1"


def test_reads_pass_through_before_commit(env):
    repos, uow = env
    repos["exchanges"].add(_exchange())
    assert uow.exchanges.get("ex-1").exchange_id == "ex-1"


def test_abort_discards_buffered_operations(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.abort()
    with pytest.raises(NotFoundError):
        repos["exchanges"].get("ex-1")
    with pytest.raises(NotFoundError):
        repos["participants"].get("ex-1", "p1")
    uow.commit()  # empty commit is a no-op


def test_empty_commit_is_noop(env):
    _, uow = env
    uow.commit()
    uow.abort()


def test_buffer_time_validation_failure_applies_nothing(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    # Wrong arity -> TypeError at buffer time, before commit.
    with pytest.raises(TypeError):
        uow.participants.update_status("ex-1")
    uow.abort()
    with pytest.raises(NotFoundError):
        repos["exchanges"].get("ex-1")


def test_repeated_commit_is_noop(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.commit()
    uow.commit()  # second commit: empty buffer, no error
    assert repos["exchanges"].get("ex-1").exchange_id == "ex-1"


def test_uow_reusable_across_commits(env):
    """A shared UnitOfWork (e.g. the Lambda-scoped instance) must keep
    buffering writes after a commit — the buffer is rebound on commit,
    so proxies must resolve it at call time."""
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.commit()
    uow.participants.add(_participant())
    uow.commit()
    assert repos["participants"].get("ex-1", "p1").user_id == "u1"


def test_operation_ordering_is_deterministic(env):
    """wishlist.save requires the participant to exist — buffering the
    save BEFORE the participant add must fail at commit, proving order
    is preserved."""
    from models import Wishlist

    repos, uow = env
    wl = Wishlist(wishlist_id="w1", participant_id="p1", items=(), updated_at=NOW)
    uow.wishlists.save(wl, "ex-1")  # participant doesn't exist yet
    uow.participants.add(_participant())
    uow.exchanges.add(_exchange())
    with pytest.raises(NotFoundError):
        uow.commit()
    # Now in dependency order — succeeds.
    participants2 = InMemoryParticipantRepository()
    repos2 = {
        "exchanges": InMemoryExchangeRepository(),
        "participants": participants2,
        "restrictions": InMemoryRestrictionRepository(),
        "wishlists": InMemoryWishlistRepository(participants2),
        "assignments": InMemoryAssignmentRepository(),
        "gifts": InMemoryGiftProgressRepository(),
        "proposals": InMemoryPendingRecoveryRepository(),
    }
    uow2 = InMemoryUnitOfWork(**repos2)
    uow2.participants.add(_participant())
    uow2.wishlists.save(wl, "ex-1")
    uow2.commit()
    assert repos2["wishlists"].get_for_participant("ex-1", "p1")


def test_context_manager_commits_on_success(env):
    repos, _ = env
    with InMemoryUnitOfWork(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        wishlists=repos["wishlists"],
        assignments=repos["assignments"],
        gifts=repos["gifts"],
        proposals=repos["proposals"],
    ) as uow:
        uow.exchanges.add(_exchange())
    assert repos["exchanges"].get("ex-1").exchange_id == "ex-1"


def test_context_manager_aborts_on_exception(env):
    repos, _ = env
    with pytest.raises(RuntimeError):
        with InMemoryUnitOfWork(
            exchanges=repos["exchanges"],
            participants=repos["participants"],
            restrictions=repos["restrictions"],
            wishlists=repos["wishlists"],
            assignments=repos["assignments"],
            gifts=repos["gifts"],
            proposals=repos["proposals"],
        ) as uow:
            uow.exchanges.add(_exchange())
            raise RuntimeError("boom")
    with pytest.raises(NotFoundError):
        repos["exchanges"].get("ex-1")


def test_commit_failure_propagates(env):
    """A domain failure during commit propagates; the buffer is cleared
    so the failed operation cannot be silently retried."""
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.exchanges.add(_exchange())  # duplicate -> DuplicateError at commit
    with pytest.raises(DuplicateError):
        uow.commit()
    uow.commit()  # buffer was cleared; retry is a no-op


def test_underlying_repos_unaffected_outside_uow(env):
    repos, uow = env
    repos["exchanges"].add(_exchange())
    uow.participants.add(_participant())
    uow.abort()
    # Direct repo still works normally.
    repos["participants"].add(_participant())
    assert repos["participants"].get("ex-1", "p1")


# -- roster_version ------------------------------------------------------------


def test_roster_version_default_and_legacy_deserialize():
    from models import Exchange
    ex = _exchange()
    assert ex.roster_version == 0
    data = ex.to_dict()
    del data["roster_version"]
    legacy = Exchange.from_dict(data)
    assert legacy.roster_version == 0
    assert "roster_version" in ex.to_dict()


def test_bump_roster_version_once_per_exchange(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.participants.add(_participant())
    uow.commit()
    uow2 = InMemoryUnitOfWork(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        wishlists=repos["wishlists"],
        assignments=repos["assignments"],
        gifts=repos["gifts"],
        proposals=repos["proposals"],
    )
    uow2.participants.add(_participant(pid="p2", uid="u2"))
    uow2.bump_roster_version("ex-1")
    uow2.bump_roster_version("ex-1")  # collapses to one increment
    uow2.commit()
    assert repos["exchanges"].get("ex-1").roster_version == 1
    # version untouched
    assert repos["exchanges"].get("ex-1").version == 1


def test_bump_abort_discards(env):
    repos, uow = env
    repos["exchanges"].add(_exchange())
    uow.bump_roster_version("ex-1")
    uow.abort()
    uow.commit()
    assert repos["exchanges"].get("ex-1").roster_version == 0


def test_bump_missing_exchange_fails(env):
    repos, uow = env
    uow.bump_roster_version("ex-1")
    with pytest.raises(NotFoundError):
        uow.commit()


def test_memory_add_plus_bump_rejected_consistently(env):
    repos, uow = env
    uow.exchanges.add(_exchange())
    uow.bump_roster_version("ex-1")
    with pytest.raises(ConsistencyError):
        uow.commit()
    # nothing partially applied — the exchange was never persisted
    with pytest.raises(NotFoundError):
        repos["exchanges"].get("ex-1")


def test_memory_update_plus_bump_single_increment(env):
    from dataclasses import replace
    repos, uow = env
    repos["exchanges"].add(_exchange())
    uow.exchanges.update(replace(_exchange(), name="New"), expected_version=1)
    uow.bump_roster_version("ex-1")
    uow.bump_roster_version("ex-1")
    uow.commit()
    ex = repos["exchanges"].get("ex-1")
    assert ex.name == "New"
    assert ex.roster_version == 1


# -- check_participant_status ---------------------------------------------------


def test_check_participant_status_passes(env):
    from dataclasses import replace

    repos, uow = env
    repos["exchanges"].add(_exchange())
    repos["participants"].add(_participant())
    uow.check_participant_status(
        "ex-1", "p1", ParticipantStatus.JOINED
    )
    uow.exchanges.update(
        replace(_exchange(), name="Y"), expected_version=1
    )
    uow.commit()
    assert repos["exchanges"].get("ex-1").name == "Y"


def test_check_participant_status_failure_applies_nothing(env):
    """Checks evaluate against pre-commit state BEFORE buffered writes
    apply — a failed check leaves no partial writes."""
    repos, uow = env
    repos["exchanges"].add(_exchange())
    repos["participants"].add(_participant())
    uow.check_participant_status(
        "ex-1", "p1", ParticipantStatus.DROPPED_OUT
    )
    uow.participants.update_status(
        "ex-1", "p1", ParticipantStatus.DROPPED_OUT
    )
    with pytest.raises(ConsistencyError):
        uow.commit()
    # pre-commit state was JOINED -> check failed -> status unchanged
    assert repos["participants"].get(
        "ex-1", "p1"
    ).participation_status is ParticipantStatus.JOINED


def test_check_participant_status_missing_participant(env):
    _, uow = env
    uow.check_participant_status(
        "ex-1", "ghost", ParticipantStatus.JOINED
    )
    with pytest.raises(ConsistencyError):
        uow.commit()

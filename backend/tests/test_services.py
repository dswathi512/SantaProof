"""Tests for ExchangeService and ParticipantService (Phase 5B)."""

from datetime import UTC, date, datetime

import pytest

from models import (
    ExchangeStatus,
    OrganizerParticipationMode,
    ParticipantStatus,
    User,
)
from repositories import (
    InMemoryExchangeRepository,
    InMemoryParticipantRepository,
    InMemoryRestrictionRepository,
    InMemoryUserRepository,
)
from services import (
    DuplicateParticipationError,
    ExchangeNotAcceptingParticipantsError,
    ExchangeNotFoundError,
    ExchangeService,
    InvalidLifecycleTransitionError,
    InvalidOrganizerModeError,
    InvalidParticipantTransitionError,
    InvalidRestrictionError,
    ParticipantNotFoundError,
    ParticipantService,
    UnauthorizedError,
    UserNotFoundError,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
FUTURE = date(2026, 12, 25)
PAST = date(2020, 1, 1)


@pytest.fixture
def env():
    users = InMemoryUserRepository()
    exchanges = InMemoryExchangeRepository()
    participants = InMemoryParticipantRepository()
    restrictions = InMemoryRestrictionRepository()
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
    return {
        "users": users,
        "exchanges": exchanges,
        "participants": participants,
        "restrictions": restrictions,
        "exchange_service": exchange_service,
        "participant_service": participant_service,
    }


def open_exchange(env, organizer="org", mode=OrganizerParticipationMode.ORGANIZER_ONLY):
    ex = env["exchange_service"].create_exchange(
        organizer_id=organizer,
        name="Xmas",
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=mode,
        exchange_id="ex-1",
        created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id=organizer, target=ExchangeStatus.OPEN
    )
    return ex


# --- exchange creation -------------------------------------------------------


def test_create_organizer_only_exchange(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org",
        name="Xmas",
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-1",
        created_at=NOW,
    )
    assert ex.status is ExchangeStatus.DRAFT
    assert ex.organizer_id == "org"
    assert env["participants"].list_by_exchange("ex-1") == ()


def test_create_organizer_and_participant_exchange(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org",
        name="Xmas",
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-1",
        created_at=NOW,
    )
    members = env["participants"].list_by_exchange(ex.exchange_id)
    assert len(members) == 1
    assert members[0].user_id == "org"
    assert members[0].participation_status is ParticipantStatus.JOINED


def test_create_rejects_invalid_mode_and_unknown_organizer(env):
    with pytest.raises(InvalidOrganizerModeError):
        env["exchange_service"].create_exchange(
            organizer_id="org",
            name="X",
            budget_amount=10.0,
            currency="USD",
            exchange_date=FUTURE,
            organizer_mode="bogus",
        )
    with pytest.raises(UserNotFoundError):
        env["exchange_service"].create_exchange(
            organizer_id="ghost",
            name="X",
            budget_amount=10.0,
            currency="USD",
            exchange_date=FUTURE,
            organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        )


# --- exchange reads / updates ------------------------------------------------


def test_get_and_list_by_organizer(env):
    open_exchange(env)
    env["exchange_service"].create_exchange(
        organizer_id="alice",
        name="Other",
        budget_amount=20.0,
        currency="EUR",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-2",
        created_at=NOW,
    )
    assert env["exchange_service"].get_exchange("ex-1").name == "Xmas"
    organized = env["exchange_service"].list_exchanges_by_organizer("org")
    assert {e.exchange_id for e in organized} == {"ex-1"}
    with pytest.raises(ExchangeNotFoundError):
        env["exchange_service"].get_exchange("ghost")


def test_update_settings_organizer_only_and_editable_status(env):
    ex = open_exchange(env)
    with pytest.raises(UnauthorizedError):
        env["exchange_service"].update_settings(
            ex.exchange_id, actor_user_id="alice", name="Hijacked"
        )
    updated = env["exchange_service"].update_settings(
        ex.exchange_id, actor_user_id="org", name="New name", budget_amount=75.0
    )
    assert updated.name == "New name"
    assert updated.budget_amount == 75.0
    assert updated.version > ex.version  # version bumped on every write

    # CLOSED exchanges are no longer editable
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.CLOSED
    )
    with pytest.raises(ExchangeNotAcceptingParticipantsError):
        env["exchange_service"].update_settings(
            ex.exchange_id, actor_user_id="org", name="Too late"
        )


# --- lifecycle ----------------------------------------------------------------


def test_lifecycle_transitions(env):
    ex = open_exchange(env)
    svc = env["exchange_service"]
    # DRAFT -> OPEN already done inside open_exchange; force another path:
    ex2 = svc.create_exchange(
        organizer_id="org", name="Y", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-9", created_at=NOW,
    )
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.transition_status(ex2.exchange_id, actor_user_id="org",
                              target=ExchangeStatus.COMPLETED)  # skips states
    svc.transition_status(ex2.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN)
    svc.transition_status(ex2.exchange_id, actor_user_id="org", target=ExchangeStatus.CLOSED)
    svc.transition_status(ex2.exchange_id, actor_user_id="org", target=ExchangeStatus.COMPLETED)
    with pytest.raises(InvalidLifecycleTransitionError):
        svc.transition_status(ex2.exchange_id, actor_user_id="org",
                              target=ExchangeStatus.OPEN)  # terminal
    assert svc.get_exchange("ex-9").status is ExchangeStatus.COMPLETED
    # non-organizer cannot transition
    with pytest.raises(UnauthorizedError):
        svc.transition_status(ex.exchange_id, actor_user_id="alice",
                              target=ExchangeStatus.CANCELLED)


# --- participant service: join -------------------------------------------------


def test_join_exchange_success(env):
    ex = open_exchange(env)
    p = env["participant_service"].join_exchange(
        ex.exchange_id, user_id="alice", participant_id="p-alice"
    )
    assert p.user_id == "alice"
    assert p.participation_status is ParticipantStatus.JOINED


def test_join_rejects_duplicate_user_even_with_new_participant_id(env):
    ex = open_exchange(env)
    svc = env["participant_service"]
    svc.join_exchange(ex.exchange_id, user_id="alice", participant_id="p1")
    with pytest.raises(DuplicateParticipationError):
        svc.join_exchange(ex.exchange_id, user_id="alice", participant_id="p2")


def test_join_rejects_closed_and_draft_exchange(env):
    svc = env["participant_service"]
    ex_draft = env["exchange_service"].create_exchange(
        organizer_id="org", name="D", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-draft", created_at=NOW,
    )
    with pytest.raises(ExchangeNotAcceptingParticipantsError):
        svc.join_exchange(ex_draft.exchange_id, user_id="alice")

    ex = open_exchange(env)
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.CLOSED
    )
    with pytest.raises(ExchangeNotAcceptingParticipantsError):
        svc.join_exchange(ex.exchange_id, user_id="bob")


def test_join_rejects_unknown_user_and_exchange(env):
    ex = open_exchange(env)
    svc = env["participant_service"]
    with pytest.raises(UserNotFoundError):
        svc.join_exchange(ex.exchange_id, user_id="ghost")
    with pytest.raises(ExchangeNotFoundError):
        svc.join_exchange("ghost-ex", user_id="alice")


# --- participant status ---------------------------------------------------------


def _joined(env, user="alice", pid="p-alice"):
    ex = open_exchange(env)
    p = env["participant_service"].join_exchange(
        ex.exchange_id, user_id=user, participant_id=pid
    )
    return ex, p


def test_leave_exchange_self_service(env):
    ex, p = _joined(env)
    svc = env["participant_service"]
    updated = svc.leave_exchange(ex.exchange_id, p.participant_id,
                                 actor_user_id="alice")
    assert updated.participation_status is ParticipantStatus.DROPPED_OUT


def test_status_update_unauthorized_for_other_users(env):
    ex, p = _joined(env)
    svc = env["participant_service"]
    with pytest.raises(UnauthorizedError):
        svc.update_status(ex.exchange_id, p.participant_id,
                          ParticipantStatus.REMOVED, actor_user_id="bob")
    # organizer CAN manage participants
    updated = svc.update_status(ex.exchange_id, p.participant_id,
                                ParticipantStatus.REMOVED, actor_user_id="org")
    assert updated.participation_status is ParticipantStatus.REMOVED


def test_invalid_status_transition_rejected(env):
    ex, p = _joined(env)
    svc = env["participant_service"]
    svc.leave_exchange(ex.exchange_id, p.participant_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.update_status(ex.exchange_id, p.participant_id,
                          ParticipantStatus.JOINED, actor_user_id="alice")


# --- organizer participation semantics -------------------------------------------


def test_organizer_only_not_counted_as_participant(env):
    ex = open_exchange(env)  # ORGANIZER_ONLY default
    assert env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    ) == ()


def test_organizer_player_counted_once_as_normal_participant(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-op", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    members = env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    )
    assert len(members) == 1
    assert members[0].user_id == "org"
    # the organizer-player joins through normal rules like anyone else
    with pytest.raises(DuplicateParticipationError):
        env["participant_service"].join_exchange(ex.exchange_id, user_id="org")


# --- restrictions -----------------------------------------------------------------


def _ex_with_two(env):
    ex = open_exchange(env)
    svc = env["participant_service"]
    a = svc.join_exchange(ex.exchange_id, user_id="alice", participant_id="pa")
    b = svc.join_exchange(ex.exchange_id, user_id="bob", participant_id="pb")
    return ex, a, b


def test_add_valid_directed_restriction(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    r = svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    assert (r.giver_id, r.recipient_id) == ("pa", "pb")
    # reverse direction NOT implied
    assert not any(
        x.giver_id == "pb" and x.recipient_id == "pa"
        for x in svc.list_restrictions(ex.exchange_id, actor_user_id="alice")
    )


def test_restriction_self_and_unknown_rejected(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    with pytest.raises(InvalidRestrictionError):
        svc.add_restriction(
            ex.exchange_id, actor_user_id="alice",
            giver_participant_id=a.participant_id,
            recipient_participant_id=a.participant_id,
        )
    with pytest.raises(ParticipantNotFoundError):
        svc.add_restriction(
            ex.exchange_id, actor_user_id="alice",
            giver_participant_id=a.participant_id,
            recipient_participant_id="ghost",
        )


def test_restriction_cross_exchange_rejected(env):
    ex, a, b = _ex_with_two(env)
    # participant in a DIFFERENT exchange
    ex2 = env["exchange_service"].create_exchange(
        organizer_id="org", name="Y", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_ONLY,
        exchange_id="ex-2", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex2.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    svc = env["participant_service"]
    other = svc.join_exchange(ex2.exchange_id, user_id="carol",
                              participant_id="pc")
    with pytest.raises(ParticipantNotFoundError):
        svc.add_restriction(
            ex.exchange_id, actor_user_id="alice",
            giver_participant_id=a.participant_id,
            recipient_participant_id=other.participant_id,
        )


def test_restriction_duplicate_and_actor_must_be_giver(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    with pytest.raises(InvalidRestrictionError):
        svc.add_restriction(
            ex.exchange_id, actor_user_id="alice",
            giver_participant_id=a.participant_id,
            recipient_participant_id=b.participant_id,
        )
    # bob cannot add a restriction on alice's behalf
    with pytest.raises(UnauthorizedError):
        svc.add_restriction(
            ex.exchange_id, actor_user_id="bob",
            giver_participant_id=a.participant_id,
            recipient_participant_id=b.participant_id,
        )


# --- organizer_mode persistence and enforcement ---------------------------------


def test_organizer_mode_persisted_on_exchange(env):
    ex = open_exchange(env, mode=OrganizerParticipationMode.ORGANIZER_ONLY)
    stored = env["exchanges"].get(ex.exchange_id)
    assert stored.organizer_mode is OrganizerParticipationMode.ORGANIZER_ONLY


def test_organizer_mode_survives_serialization(env):
    from models import Exchange

    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-ser", created_at=NOW,
    )
    payload = ex.to_dict()
    assert payload["organizer_mode"] == "organizer_and_participant"
    restored = Exchange.from_dict(payload)
    assert restored.organizer_mode is OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT
    # legacy payloads without the field default to ORGANIZER_ONLY
    legacy = {k: v for k, v in payload.items() if k != "organizer_mode"}
    assert Exchange.from_dict(legacy).organizer_mode is (
        OrganizerParticipationMode.ORGANIZER_ONLY
    )


def test_organizer_only_cannot_join_later(env):
    ex = open_exchange(env)  # ORGANIZER_ONLY
    with pytest.raises(UnauthorizedError):
        env["participant_service"].join_exchange(
            ex.exchange_id, user_id="org", participant_id="p-org-late"
        )
    assert env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    ) == ()


def test_organizer_and_participant_cannot_join_second_time(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-op2", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    with pytest.raises(DuplicateParticipationError):
        env["participant_service"].join_exchange(
            ex.exchange_id, user_id="org", participant_id="p-org-2"
        )
    # exactly one organizer participant record exists
    members = env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    )
    assert len([m for m in members if m.user_id == "org"]) == 1


def test_update_settings_cannot_change_organizer_mode(env):
    ex = open_exchange(env, mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT)
    updated = env["exchange_service"].update_settings(
        ex.exchange_id, actor_user_id="org", name="Renamed"
    )
    assert updated.organizer_mode is OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT


# --- roster read authorization -----------------------------------------------------


def _ex_with_members(env):
    ex = open_exchange(env)
    svc = env["participant_service"]
    a = svc.join_exchange(ex.exchange_id, user_id="alice", participant_id="pa")
    b = svc.join_exchange(ex.exchange_id, user_id="bob", participant_id="pb")
    return ex, a, b


def test_joined_participant_can_read_roster(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    members = svc.list_participants(ex.exchange_id, actor_user_id="alice")
    assert {m.participant_id for m in members} == {"pa", "pb"}
    assert svc.get_participant(
        ex.exchange_id, "pb", actor_user_id="alice"
    ).user_id == "bob"


def test_unauthorized_user_cannot_read_roster(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    with pytest.raises(UnauthorizedError):
        svc.list_participants(ex.exchange_id, actor_user_id="carol")
    with pytest.raises(UnauthorizedError):
        svc.get_participant(ex.exchange_id, "pa", actor_user_id="carol")
    # existence is not leaked to unauthorized actors either
    with pytest.raises(UnauthorizedError):
        svc.get_participant(ex.exchange_id, "ghost", actor_user_id="carol")


def test_dropped_out_participant_loses_roster_access(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    svc.leave_exchange(ex.exchange_id, a.participant_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.list_participants(ex.exchange_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.get_participant(ex.exchange_id, "pb", actor_user_id="alice")


def test_removed_participant_loses_roster_access(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    svc.update_status(ex.exchange_id, b.participant_id,
                      ParticipantStatus.REMOVED, actor_user_id="org")
    with pytest.raises(UnauthorizedError):
        svc.list_participants(ex.exchange_id, actor_user_id="bob")


# --- participant status rules --------------------------------------------------------


def test_participant_cannot_mark_self_removed(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    with pytest.raises(UnauthorizedError):
        svc.update_status(ex.exchange_id, a.participant_id,
                          ParticipantStatus.REMOVED, actor_user_id="alice")
    # organizer CAN remove
    updated = svc.update_status(ex.exchange_id, a.participant_id,
                                ParticipantStatus.REMOVED, actor_user_id="org")
    assert updated.participation_status is ParticipantStatus.REMOVED


def test_terminal_states_cannot_reverse(env):
    ex, a, b = _ex_with_members(env)
    svc = env["participant_service"]
    svc.leave_exchange(ex.exchange_id, a.participant_id, actor_user_id="alice")
    # even the organizer cannot resurrect a dropped-out participant
    with pytest.raises(InvalidParticipantTransitionError):
        svc.update_status(ex.exchange_id, a.participant_id,
                          ParticipantStatus.JOINED, actor_user_id="org")


# --- no assignment-mapping access -------------------------------------------------


def test_services_expose_no_assignment_mapping_access(env):
    """Neither service may hand out assignment mappings to organizers."""
    import services.exchange_service as ex_mod
    import services.participant_service as p_mod

    for mod in (ex_mod, p_mod):
        for name in dir(mod):
            cls = getattr(mod, name)
            if isinstance(cls, type) and name.endswith("Service"):
                public = {
                    m for m in dir(cls)
                    if not m.startswith("_")
                }
                assert not any("assignment" in m.lower() or "mapping" in m.lower()
                               for m in public)


# --- organizer-player self-removal ----------------------------------------------


def _organizer_player_exchange(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-op2", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    org_participant = env["participant_service"].list_participants(
        ex.exchange_id, actor_user_id="org"
    )[0]
    return ex, org_participant


def test_organizer_player_cannot_self_remove(env):
    ex, org_p = _organizer_player_exchange(env)
    svc = env["participant_service"]
    with pytest.raises(UnauthorizedError):
        svc.update_status(
            ex.exchange_id, org_p.participant_id,
            ParticipantStatus.REMOVED, actor_user_id="org",
        )
    # record untouched
    assert svc.get_participant(
        ex.exchange_id, org_p.participant_id, actor_user_id="org"
    ).participation_status is ParticipantStatus.JOINED


def test_organizer_player_self_leave_succeeds(env):
    ex, org_p = _organizer_player_exchange(env)
    svc = env["participant_service"]
    updated = svc.leave_exchange(
        ex.exchange_id, org_p.participant_id, actor_user_id="org"
    )
    assert updated.participation_status is ParticipantStatus.DROPPED_OUT


def test_organizer_removes_other_participant_still_allowed(env):
    ex, org_p = _organizer_player_exchange(env)
    svc = env["participant_service"]
    alice = svc.join_exchange(ex.exchange_id, user_id="alice")
    updated = svc.update_status(
        ex.exchange_id, alice.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    assert updated.participation_status is ParticipantStatus.REMOVED


# --- restriction read authorization ----------------------------------------------


def test_restriction_own_giver_access_only(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    # alice sees her own restriction
    own = svc.list_restrictions(ex.exchange_id, actor_user_id="alice")
    assert len(own) == 1 and own[0].giver_id == a.participant_id
    # bob created none -> empty, not alice's
    assert svc.list_restrictions(ex.exchange_id, actor_user_id="bob") == ()


def test_restriction_cannot_read_other_givers(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    # bob's view excludes alice's restriction entirely
    assert all(
        r.giver_id == b.participant_id
        for r in svc.list_restrictions(ex.exchange_id, actor_user_id="bob")
    )


def test_restriction_outsider_denied(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    with pytest.raises(UnauthorizedError):
        svc.list_restrictions(ex.exchange_id, actor_user_id="carol")


def test_restriction_dropped_and_removed_denied(env):
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    svc.leave_exchange(ex.exchange_id, a.participant_id, actor_user_id="alice")
    with pytest.raises(UnauthorizedError):
        svc.list_restrictions(ex.exchange_id, actor_user_id="alice")
    svc.update_status(
        ex.exchange_id, b.participant_id,
        ParticipantStatus.REMOVED, actor_user_id="org",
    )
    with pytest.raises(UnauthorizedError):
        svc.list_restrictions(ex.exchange_id, actor_user_id="bob")


def test_restriction_organizer_only_denied(env):
    # ORGANIZER_ONLY creator has no participant record and no documented
    # product requirement grants organizer read access to restrictions.
    ex, a, b = _ex_with_two(env)
    svc = env["participant_service"]
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=a.participant_id,
        recipient_participant_id=b.participant_id,
    )
    with pytest.raises(UnauthorizedError):
        svc.list_restrictions(ex.exchange_id, actor_user_id="org")


def test_restriction_organizer_player_sees_only_own(env):
    ex = env["exchange_service"].create_exchange(
        organizer_id="org", name="X", budget_amount=10.0, currency="USD",
        exchange_date=FUTURE,
        organizer_mode=OrganizerParticipationMode.ORGANIZER_AND_PARTICIPANT,
        exchange_id="ex-op3", created_at=NOW,
    )
    env["exchange_service"].transition_status(
        ex.exchange_id, actor_user_id="org", target=ExchangeStatus.OPEN
    )
    svc = env["participant_service"]
    org_p = svc.list_participants(ex.exchange_id, actor_user_id="org")[0]
    alice = svc.join_exchange(ex.exchange_id, user_id="alice")
    svc.add_restriction(
        ex.exchange_id, actor_user_id="alice",
        giver_participant_id=alice.participant_id,
        recipient_participant_id=org_p.participant_id,
    )
    # organizer-player sees only restrictions they created as giver: none
    assert svc.list_restrictions(ex.exchange_id, actor_user_id="org") == ()
    # alice sees her own
    assert len(
        svc.list_restrictions(ex.exchange_id, actor_user_id="alice")
    ) == 1

"""Shared builders for SantaProof end-to-end integration tests.

Every helper wires REAL services over fresh in-memory repositories.
Tests may inspect repository state directly (trusted backend view) but
never rely on service methods leaking private mappings.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from models import (
    Exchange,
    ExchangeStatus,
    GiftProgress,
    GiftStatus,
    OrganizerParticipationMode,
    User,
    WishlistItem,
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
    ExchangeService,
    ParticipantService,
    RecoveryService,
    WishlistService,
)

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
FUTURE = date(2026, 12, 25)

ALL_USERS = ("org", "alice", "bob", "carol", "dave", "erin", "frank")


def build_env(users=ALL_USERS) -> dict:
    """Fresh repositories + all five application services."""
    participants = InMemoryParticipantRepository()
    repos = {
        "users": InMemoryUserRepository(),
        "exchanges": InMemoryExchangeRepository(),
        "participants": participants,
        "restrictions": InMemoryRestrictionRepository(),
        "wishlists": InMemoryWishlistRepository(participants),
        "assignments": InMemoryAssignmentRepository(),
        "gifts": InMemoryGiftProgressRepository(),
    }
    for uid in users:
        repos["users"].add(
            User(uid, f"{uid}@example.com", uid.title(), NOW)
        )
    repos["exchange_service"] = ExchangeService(
        users=repos["users"],
        exchanges=repos["exchanges"],
        participants=repos["participants"],
    )
    repos["participant_service"] = ParticipantService(
        users=repos["users"],
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
    )
    repos["wishlist_service"] = WishlistService(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        wishlists=repos["wishlists"],
    )
    repos["assignment_service"] = AssignmentService(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        assignments=repos["assignments"],
        wishlists=repos["wishlists"],
    )
    repos["recovery_service"] = RecoveryService(
        exchanges=repos["exchanges"],
        participants=repos["participants"],
        restrictions=repos["restrictions"],
        assignments=repos["assignments"],
        wishlists=repos["wishlists"],
        gifts=repos["gifts"],
        proposals=InMemoryPendingRecoveryRepository(),
    )
    return repos


def create_exchange(
    env: dict,
    *,
    organizer: str = "org",
    mode: OrganizerParticipationMode = (
        OrganizerParticipationMode.ORGANIZER_ONLY
    ),
    exchange_id: str = "ex-1",
    name: str = "Xmas",
) -> Exchange:
    """Create a DRAFT exchange."""
    return env["exchange_service"].create_exchange(
        organizer_id=organizer,
        name=name,
        budget_amount=50.0,
        currency="USD",
        exchange_date=FUTURE,
        organizer_mode=mode,
        exchange_id=exchange_id,
        created_at=NOW,
    )


def open_exchange(env: dict, exchange: Exchange) -> Exchange:
    return env["exchange_service"].transition_status(
        exchange.exchange_id,
        actor_user_id=exchange.organizer_id,
        target=ExchangeStatus.OPEN,
    )


def join(env: dict, exchange: Exchange, user: str):
    return env["participant_service"].join_exchange(
        exchange.exchange_id, user_id=user
    )


def participant_id(env: dict, exchange: Exchange, user: str) -> str:
    return next(
        p.participant_id
        for p in env["participants"].list_by_exchange(exchange.exchange_id)
        if p.user_id == user
    )


def add_restriction(
    env: dict, exchange: Exchange, giver_user: str, recipient_user: str
):
    return env["participant_service"].add_restriction(
        exchange.exchange_id,
        actor_user_id=giver_user,
        giver_participant_id=participant_id(env, exchange, giver_user),
        recipient_participant_id=participant_id(
            env, exchange, recipient_user
        ),
    )


def set_gift(
    env: dict,
    exchange: Exchange,
    giver_user: str,
    *,
    status: GiftStatus = GiftStatus.NOT_STARTED,
    **kwargs,
) -> GiftProgress:
    gift = GiftProgress(
        exchange_id=exchange.exchange_id,
        giver_id=participant_id(env, exchange, giver_user),
        status=status,
        **kwargs,
    )
    env["gifts"].save(gift)
    return gift


def create_wishlist(env: dict, exchange: Exchange, user: str, *item_ids: str):
    return env["wishlist_service"].create_or_update_wishlist(
        exchange.exchange_id,
        actor_user_id=user,
        items=[
            WishlistItem(item_id=iid, title=f"Gift {iid}")
            for iid in item_ids
        ],
        updated_at=NOW,
    )


def drawn_exchange(
    env: dict,
    users,
    *,
    mode: OrganizerParticipationMode = (
        OrganizerParticipationMode.ORGANIZER_ONLY
    ),
    exchange_id: str = "ex-1",
    seed: int = 1,
) -> Exchange:
    """DRAFT -> OPEN -> join -> draw -> CLOSED with generation 1."""
    ex = create_exchange(
        env, mode=mode, exchange_id=exchange_id, name=f"Exchange {exchange_id}"
    )
    open_exchange(env, ex)
    for user in users:
        join(env, ex, user)
    env["assignment_service"].run_initial_draw(
        ex.exchange_id, actor_user_id=ex.organizer_id, seed=seed
    )
    return env["exchanges"].get(exchange_id)


def active_generation(env: dict, exchange: Exchange) -> int | None:
    return env["exchanges"].get(exchange.exchange_id).active_generation


def stored_generations(env: dict, exchange: Exchange) -> tuple[int, ...]:
    return env["assignments"].list_generations(exchange.exchange_id)


def generation(env: dict, exchange: Exchange, generation: int):
    return env["assignments"].get_generation(
        exchange.exchange_id, generation
    )

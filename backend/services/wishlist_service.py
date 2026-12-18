"""Wishlist application service.

Participants manage only their OWN wishlist. There is deliberately no
method that accepts a target participant ID for reads or writes — the
actor's participant record is resolved from ``actor_user_id`` — and the
organizer gets no special access: wishlists are private to their owner.

Lifecycle rules:
- DRAFT / OPEN: JOINED participants may create, replace and read.
- CLOSED: read-only (the draw has happened; wishlists are locked).
- COMPLETED / CANCELLED: no access.
- DROPPED_OUT / REMOVED participants: no access, even though their
  participant record still exists.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from models import (
    ExchangeStatus,
    Participant,
    ParticipantStatus,
    Wishlist,
    WishlistItem,
)
from repositories import (
    ExchangeRepository,
    NotFoundError,
    ParticipantRepository,
    WishlistRepository,
)

from .errors import (
    ExchangeNotFoundError,
    InvalidWishlistError,
    UnauthorizedError,
    WishlistNotFoundError,
)

_EDITABLE_STATUSES = frozenset({ExchangeStatus.DRAFT, ExchangeStatus.OPEN})
_READABLE_STATUSES = frozenset(
    {ExchangeStatus.DRAFT, ExchangeStatus.OPEN, ExchangeStatus.CLOSED}
)


class WishlistService:
    def __init__(
        self,
        *,
        exchanges: ExchangeRepository,
        participants: ParticipantRepository,
        wishlists: WishlistRepository,
    ) -> None:
        self._exchanges = exchanges
        self._participants = participants
        self._wishlists = wishlists

    # -- public operations ----------------------------------------------------

    def create_or_update_wishlist(
        self,
        exchange_id: str,
        *,
        actor_user_id: str,
        items: Sequence[WishlistItem | dict[str, Any]],
        updated_at: datetime | None = None,
    ) -> Wishlist:
        """Create or fully replace the actor's own wishlist.

        Allowed only for a JOINED participant while the exchange is
        DRAFT or OPEN. ``items`` may contain ``WishlistItem`` instances or
        plain dicts matching the model fields."""
        exchange = self._require_exchange(exchange_id)
        participant = self._require_actor_participant(
            exchange_id, actor_user_id
        )
        if exchange.status not in _EDITABLE_STATUSES:
            raise UnauthorizedError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "wishlists can only be edited while DRAFT or OPEN"
            )
        try:
            existing = self._wishlists.get_for_participant(
                exchange_id, participant.participant_id
            )
            wishlist_id = existing.wishlist_id
        except NotFoundError:
            wishlist_id = f"wl-{uuid.uuid4().hex[:12]}"
        try:
            wishlist = Wishlist(
                wishlist_id=wishlist_id,
                participant_id=participant.participant_id,
                items=list(items),
                updated_at=updated_at or datetime.now(UTC),
            )
        except (TypeError, ValueError) as exc:
            # Do not leak item contents through the error message.
            raise InvalidWishlistError(
                f"invalid wishlist items for exchange {exchange_id!r}"
            ) from exc
        self._wishlists.save(wishlist, exchange_id)
        return wishlist

    def get_my_wishlist(
        self, exchange_id: str, *, actor_user_id: str
    ) -> Wishlist | None:
        """Return the actor's own wishlist, or ``None`` if none exists.

        Readable by a JOINED participant while the exchange is DRAFT,
        OPEN or CLOSED. There is intentionally no variant that accepts a
        target participant ID."""
        exchange = self._require_exchange(exchange_id)
        participant = self._require_actor_participant(
            exchange_id, actor_user_id
        )
        if exchange.status not in _READABLE_STATUSES:
            raise UnauthorizedError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "wishlists are no longer accessible"
            )
        try:
            return self._wishlists.get_for_participant(
                exchange_id, participant.participant_id
            )
        except NotFoundError:
            return None

    def delete_my_wishlist(
        self, exchange_id: str, *, actor_user_id: str
    ) -> None:
        """Delete the actor's own wishlist. Same edit lifecycle rules as
        ``create_or_update_wishlist``. Raises ``WishlistNotFoundError``
        when no wishlist exists."""
        exchange = self._require_exchange(exchange_id)
        participant = self._require_actor_participant(
            exchange_id, actor_user_id
        )
        if exchange.status not in _EDITABLE_STATUSES:
            raise UnauthorizedError(
                f"exchange {exchange_id!r} is {exchange.status.value!r}; "
                "wishlists can only be edited while DRAFT or OPEN"
            )
        try:
            self._wishlists.delete(exchange_id, participant.participant_id)
        except NotFoundError:
            raise WishlistNotFoundError(
                f"no wishlist exists for user {actor_user_id!r} "
                f"in exchange {exchange_id!r}"
            ) from None

    # -- internals --------------------------------------------------------------

    def _require_exchange(self, exchange_id: str):
        try:
            return self._exchanges.get(exchange_id)
        except NotFoundError:
            raise ExchangeNotFoundError(
                f"exchange not found: {exchange_id!r}"
            ) from None

    def _require_actor_participant(
        self, exchange_id: str, actor_user_id: str
    ) -> Participant:
        """Resolve the actor's participant record; must be JOINED.

        The organizer gets no bypass: an ORGANIZER_ONLY creator has no
        participant record and is denied, while an organizer-player is
        treated like any other participant (their own wishlist only).
        """
        for p in self._participants.list_by_exchange(exchange_id):
            if p.user_id == actor_user_id:
                if p.participation_status is ParticipantStatus.JOINED:
                    return p
                raise UnauthorizedError(
                    f"participant {p.participant_id!r} is "
                    f"{p.participation_status.value!r} and may not access "
                    "wishlists"
                )
        raise UnauthorizedError(
            f"user {actor_user_id!r} is not a participant of exchange "
            f"{exchange_id!r}"
        )

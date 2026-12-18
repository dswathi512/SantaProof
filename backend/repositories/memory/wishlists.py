"""In-memory WishlistRepository.

``Wishlist`` carries no ``exchange_id`` field and ``participant_id`` is
only unique within an exchange, so every operation takes ``exchange_id``
explicitly. The owning ``ParticipantRepository`` is consulted to verify
the participant actually belongs to that exchange — wishlists for unknown
participants or wrong exchanges raise ``NotFoundError``.
"""

from __future__ import annotations

import threading
from dataclasses import replace

from models import Wishlist
from repositories.errors import NotFoundError
from repositories.interfaces import ParticipantRepository, WishlistRepository


class InMemoryWishlistRepository(WishlistRepository):
    def __init__(self, participants: ParticipantRepository) -> None:
        self._participants = participants
        self._wishlists: dict[tuple[str, str], Wishlist] = {}
        self._lock = threading.RLock()

    def save(self, wishlist: Wishlist, exchange_id: str) -> None:
        if not isinstance(wishlist, Wishlist):
            raise TypeError(
                f"wishlist must be a Wishlist instance, got {type(wishlist).__name__}"
            )
        # Raises NotFoundError if the participant is unknown in this exchange.
        self._participants.get(exchange_id, wishlist.participant_id)
        key = (exchange_id, wishlist.participant_id)
        with self._lock:
            self._wishlists[key] = replace(wishlist, items=list(wishlist.items))

    def get_for_participant(
        self, exchange_id: str, participant_id: str
    ) -> Wishlist:
        key = (exchange_id, participant_id)
        with self._lock:
            try:
                return self._copy(self._wishlists[key])
            except KeyError:
                raise NotFoundError(
                    f"wishlist not found for participant {participant_id!r} "
                    f"in exchange {exchange_id!r}"
                ) from None

    def delete(self, exchange_id: str, participant_id: str) -> None:
        key = (exchange_id, participant_id)
        with self._lock:
            if self._wishlists.pop(key, None) is None:
                raise NotFoundError(
                    f"wishlist not found for participant {participant_id!r} "
                    f"in exchange {exchange_id!r}"
                )

    def list_by_exchange(self, exchange_id: str) -> tuple[Wishlist, ...]:
        with self._lock:
            return tuple(
                self._copy(w)
                for (ex, _), w in self._wishlists.items()
                if ex == exchange_id
            )

    @staticmethod
    def _copy(wishlist: Wishlist) -> Wishlist:
        # Wishlist.items is a mutable list inside a frozen model — hand
        # out a fresh list so callers cannot mutate stored state.
        return replace(wishlist, items=list(wishlist.items))

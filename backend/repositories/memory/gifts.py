"""In-memory GiftProgressRepository.

Natural key is (exchange_id, giver_id): ``save`` upserts, ``get`` raises
``NotFoundError`` for unknown givers, ``list_by_exchange`` returns all
records for an exchange.
"""

from __future__ import annotations

import threading
from dataclasses import replace

from models import GiftProgress
from repositories.errors import NotFoundError
from repositories.interfaces import GiftProgressRepository


def _copy(gift: GiftProgress) -> GiftProgress:
    # compatible_categories is a mutable list inside a frozen model.
    if gift.compatible_categories is None:
        return gift
    return replace(gift, compatible_categories=list(gift.compatible_categories))


class InMemoryGiftProgressRepository(GiftProgressRepository):
    def __init__(self) -> None:
        self._gifts: dict[tuple[str, str], GiftProgress] = {}
        self._lock = threading.RLock()

    def save(self, gift_progress: GiftProgress) -> None:
        if not isinstance(gift_progress, GiftProgress):
            raise TypeError(
                "gift_progress must be a GiftProgress instance, "
                f"got {type(gift_progress).__name__}"
            )
        key = (gift_progress.exchange_id, gift_progress.giver_id)
        with self._lock:
            self._gifts[key] = _copy(gift_progress)

    def get(self, exchange_id: str, giver_id: str) -> GiftProgress:
        with self._lock:
            try:
                return _copy(self._gifts[(exchange_id, giver_id)])
            except KeyError:
                raise NotFoundError(
                    f"gift progress not found for giver {giver_id!r} "
                    f"in exchange {exchange_id!r}"
                ) from None

    def list_by_exchange(self, exchange_id: str) -> tuple[GiftProgress, ...]:
        with self._lock:
            return tuple(
                _copy(g)
                for (ex, _), g in self._gifts.items()
                if ex == exchange_id
            )

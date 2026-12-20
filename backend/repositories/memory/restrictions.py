"""In-memory RestrictionRepository.

Restrictions are directed: (giver -> recipient) is stored independently
of (recipient -> giver). Duplicates of the identical directed pair are
rejected; the reverse direction is a distinct, allowed record.
"""

from __future__ import annotations

import threading

from models import Restriction
from repositories.errors import DuplicateError, NotFoundError
from repositories.interfaces import RestrictionRepository


class InMemoryRestrictionRepository(RestrictionRepository):
    def __init__(self) -> None:
        self._restrictions: dict[tuple[str, str, str], Restriction] = {}
        self._lock = threading.RLock()

    def add(self, restriction: Restriction) -> None:
        if not isinstance(restriction, Restriction):
            raise TypeError(
                "restriction must be a Restriction instance, "
                f"got {type(restriction).__name__}"
            )
        key = (
            restriction.exchange_id,
            restriction.giver_id,
            restriction.recipient_id,
        )
        with self._lock:
            if key in self._restrictions:
                raise DuplicateError(
                    f"restriction already exists: {restriction.giver_id!r} -> "
                    f"{restriction.recipient_id!r} in exchange "
                    f"{restriction.exchange_id!r}"
                )
            self._restrictions[key] = restriction

    def list_by_exchange(self, exchange_id: str) -> tuple[Restriction, ...]:
        with self._lock:
            return tuple(
                r
                for (ex, _, _), r in self._restrictions.items()
                if ex == exchange_id
            )

    def delete(
        self, exchange_id: str, giver_id: str, recipient_id: str
    ) -> None:
        key = (exchange_id, giver_id, recipient_id)
        with self._lock:
            if key not in self._restrictions:
                raise NotFoundError(
                    f"restriction not found: {giver_id!r} -> "
                    f"{recipient_id!r} in exchange {exchange_id!r}"
                )
            del self._restrictions[key]

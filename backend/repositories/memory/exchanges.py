"""In-memory ExchangeRepository."""

from __future__ import annotations

import threading
from dataclasses import replace

from models import Exchange
from repositories.errors import (
    DuplicateError,
    NotFoundError,
    VersionConflictError,
)
from repositories.interfaces import ExchangeRepository


class InMemoryExchangeRepository(ExchangeRepository):
    def __init__(self) -> None:
        self._exchanges: dict[str, Exchange] = {}
        self._lock = threading.RLock()

    def add(self, exchange: Exchange) -> None:
        if not isinstance(exchange, Exchange):
            raise TypeError(
                f"exchange must be an Exchange instance, got {type(exchange).__name__}"
            )
        with self._lock:
            if exchange.exchange_id in self._exchanges:
                raise DuplicateError(
                    f"exchange already exists: {exchange.exchange_id!r}"
                )
            self._exchanges[exchange.exchange_id] = exchange

    def get(self, exchange_id: str) -> Exchange:
        with self._lock:
            try:
                return self._exchanges[exchange_id]
            except KeyError:
                raise NotFoundError(f"exchange not found: {exchange_id!r}") from None

    def update(
        self,
        exchange: Exchange,
        *,
        expected_version: int | None = None,
        expected_roster_version: int | None = None,
    ) -> None:
        if not isinstance(exchange, Exchange):
            raise TypeError(
                f"exchange must be an Exchange instance, got {type(exchange).__name__}"
            )
        with self._lock:
            stored = self._exchanges.get(exchange.exchange_id)
            if stored is None:
                raise NotFoundError(f"exchange not found: {exchange.exchange_id!r}")
            if (
                expected_version is not None
                and stored.version != expected_version
            ):
                raise VersionConflictError(
                    f"exchange {exchange.exchange_id!r} version conflict: "
                    f"expected {expected_version}, stored {stored.version}"
                )
            if (
                expected_roster_version is not None
                and stored.roster_version != expected_roster_version
            ):
                raise VersionConflictError(
                    f"exchange {exchange.exchange_id!r} roster_version "
                    f"conflict: expected {expected_roster_version}, "
                    f"stored {stored.roster_version}"
                )
            self._exchanges[exchange.exchange_id] = exchange

    def list_by_organizer(self, organizer_id: str) -> tuple[Exchange, ...]:
        with self._lock:
            return tuple(
                replace(e) for e in self._exchanges.values()
                if e.organizer_id == organizer_id
            )

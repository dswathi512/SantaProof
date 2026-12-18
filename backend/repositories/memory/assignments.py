"""In-memory AssignmentRepository with atomic generation replacement.

Generations are stored per (exchange_id, generation). ``replace_generation``
validates the ENTIRE candidate set first — uniform exchange/generation,
unique givers, unique recipients, and giver set == recipient set (a
complete bijection, never a partial mapping) — and only then swaps the
stored tuple under a lock. Any failure leaves all stored state untouched.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable

from models import Assignment
from repositories.errors import ConsistencyError, NotFoundError
from repositories.interfaces import AssignmentRepository


class InMemoryAssignmentRepository(AssignmentRepository):
    def __init__(self) -> None:
        self._generations: dict[tuple[str, int], tuple[Assignment, ...]] = {}
        self._lock = threading.RLock()

    def replace_generation(
        self,
        exchange_id: str,
        generation: int,
        assignments: Iterable[Assignment],
    ) -> None:
        if not isinstance(generation, int) or isinstance(generation, bool) \
                or generation < 1:
            raise ValueError(f"generation must be a positive integer, got {generation!r}")
        assignment_list = list(assignments)
        self._validate(exchange_id, generation, assignment_list)
        stored = tuple(sorted(assignment_list, key=lambda a: a.giver_id))
        with self._lock:
            self._generations[(exchange_id, generation)] = stored

    def get_generation(
        self, exchange_id: str, generation: int
    ) -> tuple[Assignment, ...]:
        with self._lock:
            try:
                return self._generations[(exchange_id, generation)]
            except KeyError:
                raise NotFoundError(
                    f"no assignments for exchange {exchange_id!r} "
                    f"generation {generation}"
                ) from None

    def get_for_giver(
        self, exchange_id: str, generation: int, giver_id: str
    ) -> Assignment | None:
        with self._lock:
            for a in self._generations.get((exchange_id, generation), ()):
                if a.giver_id == giver_id:
                    return a
            return None

    def get_for_recipient(
        self, exchange_id: str, generation: int, recipient_id: str
    ) -> Assignment | None:
        with self._lock:
            for a in self._generations.get((exchange_id, generation), ()):
                if a.recipient_id == recipient_id:
                    return a
            return None

    def list_generations(self, exchange_id: str) -> tuple[int, ...]:
        with self._lock:
            return tuple(
                sorted(
                    gen
                    for (ex, gen) in self._generations
                    if ex == exchange_id
                )
            )

    # -- validation --------------------------------------------------------

    @staticmethod
    def _validate(
        exchange_id: str, generation: int, assignments: list[Assignment]
    ) -> None:
        if not assignments:
            raise ConsistencyError("assignment generation cannot be empty")
        givers: set[str] = set()
        recipients: set[str] = set()
        for a in assignments:
            if not isinstance(a, Assignment):
                raise TypeError(
                    "assignments must be Assignment instances, "
                    f"got {type(a).__name__}"
                )
            if a.exchange_id != exchange_id:
                raise ConsistencyError(
                    f"assignment exchange {a.exchange_id!r} does not match "
                    f"{exchange_id!r}"
                )
            if a.generation != generation:
                raise ConsistencyError(
                    f"assignment generation {a.generation} does not match "
                    f"{generation}"
                )
            if a.giver_id in givers:
                raise ConsistencyError(f"duplicate giver: {a.giver_id!r}")
            if a.recipient_id in recipients:
                raise ConsistencyError(f"duplicate recipient: {a.recipient_id!r}")
            givers.add(a.giver_id)
            recipients.add(a.recipient_id)
        if givers != recipients:
            raise ConsistencyError(
                "assignment set is not a complete bijection: giver set "
                f"{sorted(givers)} != recipient set {sorted(recipients)}"
            )

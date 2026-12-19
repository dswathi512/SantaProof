"""In-memory UnitOfWork for service-level testing.

Buffers mutating repository calls and applies them, in order, on
``commit()``. This provides application-level transactional *shape* —
single commit point, abort semantics, deterministic ordering — for
tests and local development.

IT DOES NOT PROVIDE database-level atomicity: there is no cross-process
isolation, no rollback of earlier writes if a later buffered operation
fails mid-commit, and no protection against concurrent access beyond
what the underlying in-memory repositories already offer. The DynamoDB
UnitOfWork (a later phase) is the implementation that commits a single
``TransactWriteItems`` and is genuinely atomic.
"""

from __future__ import annotations

import inspect
from typing import Any

from models import ParticipantStatus

from ..errors import ConsistencyError, NotFoundError
from ..interfaces import UnitOfWork

# Method names that mutate state on the repository interfaces. Anything
# not listed is treated as a read and delegated immediately. Kept
# explicit so a new mutator added to an interface is a conscious choice.
_MUTATING_METHODS = frozenset(
    {
        "add",
        "update",
        "update_status",
        "save",
        "delete",
        "replace_generation",
        "create",
        "transition_status",
        "provision",
    }
)


class _BufferedRepository:
    """Proxy exposing one repository's interface.

    Reads delegate to the wrapped repository live. Mutations are
    validated (existence + signature binding) and appended to the
    owning UnitOfWork's buffer instead of being applied. The buffer is
    resolved at call time — ``commit()`` rebinds it, so capturing the
    list object here would silently drop writes after the first
    commit.
    """

    __slots__ = ("_repo", "_owner")

    def __init__(self, repo: Any, owner: InMemoryUnitOfWork) -> None:
        object.__setattr__(self, "_repo", repo)
        object.__setattr__(self, "_owner", owner)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._repo, name)
        if name not in _MUTATING_METHODS:
            return attr
        signature = inspect.signature(attr)
        owner = object.__getattribute__(self, "_owner")

        def _buffered(*args: Any, **kwargs: Any) -> None:
            # Bind now so arity/type-shape errors surface at call time,
            # not mid-commit after earlier writes may have applied.
            signature.bind(*args, **kwargs)
            owner._buffer.append((self._repo, name, args, kwargs))

        return _buffered


class InMemoryUnitOfWork(UnitOfWork):
    """Buffers writes across the in-memory repositories.

    Constructor takes the repository instances to coordinate; each is
    wrapped in a buffering proxy exposed under the UnitOfWork attribute
    of the same name. ``commit()`` applies buffered operations in the
    order they were recorded; ``abort()`` discards them.

    Limitation: commit is sequential application, not atomic. If
    operation N fails, operations 1..N-1 remain applied. Callers that
    need failure-atomicity must use the DynamoDB UnitOfWork.
    """

    def __init__(
        self,
        *,
        exchanges: Any,
        participants: Any,
        restrictions: Any,
        wishlists: Any,
        assignments: Any,
        gifts: Any,
        proposals: Any,
    ) -> None:
        self._buffer: list[tuple[Any, str, tuple, dict]] = []
        self.exchanges = _BufferedRepository(exchanges, self)
        self.participants = _BufferedRepository(participants, self)
        self.restrictions = _BufferedRepository(restrictions, self)
        self.wishlists = _BufferedRepository(wishlists, self)
        self.assignments = _BufferedRepository(assignments, self)
        self.gifts = _BufferedRepository(gifts, self)
        self.proposals = _BufferedRepository(proposals, self)
        self._repos = {
            "exchanges": exchanges,
            "participants": participants,
            "restrictions": restrictions,
            "wishlists": wishlists,
            "assignments": assignments,
            "gifts": gifts,
            "proposals": proposals,
        }
        self._bumps: list[str] = []
        self._checks: list[tuple[str, str, ParticipantStatus]] = []

    def bump_roster_version(self, exchange_id: str) -> None:
        self._bumps.append(exchange_id)

    def check_participant_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> None:
        if not isinstance(status, ParticipantStatus):
            status = ParticipantStatus(status)
        self._checks.append((exchange_id, participant_id, status))

    def commit(self) -> None:
        ops = self._buffer
        bumps = self._bumps
        checks = self._checks
        self._buffer = []
        self._bumps = []
        self._checks = []
        # A roster bump cannot combine with exchange creation in one
        # commit — the base roster_version is unknown. Checked BEFORE
        # applying anything so a rejected commit leaves no partial
        # writes; matches the DynamoUnitOfWork rejection.
        added = {
            args[0].exchange_id
            for repo, name, args, _ in ops
            if repo is self._repos["exchanges"] and name == "add"
        }
        clash = added.intersection(bumps)
        if clash:
            raise ConsistencyError(
                "bump_roster_version cannot be combined with exchange "
                f"creation in one commit: {sorted(clash)!r}"
            )
        # Buffered status checks evaluate against pre-commit state,
        # matching DynamoDB ConditionCheck semantics (conditions see the
        # item as it was before the transaction).
        for check_exchange_id, check_pid, check_status in checks:
            try:
                current = self._repos["participants"].get(
                    check_exchange_id, check_pid
                )
            except NotFoundError as exc:
                raise ConsistencyError(
                    f"participant check failed: {check_pid!r} not found "
                    f"in exchange {check_exchange_id!r}"
                ) from exc
            if current.participation_status is not check_status:
                raise ConsistencyError(
                    f"participant {check_pid!r} status is "
                    f"{current.participation_status.value!r}, expected "
                    f"{check_status.value!r}"
                )
        for repo, name, args, kwargs in ops:
            getattr(repo, name)(*args, **kwargs)
        # Roster bumps apply once per exchange, after buffered writes.
        seen: set[str] = set()
        for exchange_id in bumps:
            if exchange_id in seen:
                continue
            seen.add(exchange_id)
            from dataclasses import replace

            exchange = self._repos["exchanges"].get(exchange_id)
            self._repos["exchanges"].update(
                replace(exchange, roster_version=exchange.roster_version + 1)
            )

    def abort(self) -> None:
        self._buffer.clear()
        self._bumps.clear()
        self._checks.clear()

"""In-memory PendingRecoveryRepository.

Mirrors the DynamoDB adapter's semantics — conditional creation,
single pending pointer, attempt counter, retained history — without
requiring AWS. Used by tests and local development.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime

from models import (
    RecoveryProposal,
    RecoveryProposalStatus,
    RecoveryProposalSummary,
)
from repositories.errors import (
    ConsistencyError,
    DuplicateError,
    NotFoundError,
)
from repositories.interfaces import PendingRecoveryRepository

_STATE_PENDING = "pending"
_STATE_NEXT = "next_attempt"


class InMemoryPendingRecoveryRepository(PendingRecoveryRepository):
    def __init__(self) -> None:
        self._proposals: dict[tuple[str, str], RecoveryProposal] = {}
        # exchange_id -> {"pending": proposal_id | None, "next_attempt": int}
        self._state: dict[str, dict[str, object]] = {}
        self._lock = threading.RLock()

    def next_attempt(self, exchange_id: str) -> int:
        with self._lock:
            state = self._state.get(exchange_id)
            if state is None:
                return 1
            return int(state[_STATE_NEXT])  # type: ignore[arg-type]

    def create(
        self, proposal: RecoveryProposal, *, expected_attempt: int
    ) -> None:
        if not isinstance(proposal, RecoveryProposal):
            raise TypeError(
                "proposal must be a RecoveryProposal instance, "
                f"got {type(proposal).__name__}"
            )
        if proposal.status is not RecoveryProposalStatus.PENDING:
            raise ValueError("only PENDING proposals can be created")
        if proposal.attempt != expected_attempt:
            raise ValueError(
                f"proposal attempt {proposal.attempt} does not match "
                f"expected_attempt {expected_attempt}"
            )
        key = (proposal.exchange_id, proposal.proposal_id)
        with self._lock:
            if key in self._proposals:
                raise DuplicateError(
                    f"proposal already exists: {proposal.proposal_id!r} "
                    f"in exchange {proposal.exchange_id!r}"
                )
            state = self._state.setdefault(
                proposal.exchange_id,
                {_STATE_PENDING: None, _STATE_NEXT: 1},
            )
            if state[_STATE_PENDING] is not None:
                raise ConsistencyError(
                    f"exchange {proposal.exchange_id!r} already has a "
                    "pending recovery proposal"
                )
            if int(state[_STATE_NEXT]) != expected_attempt:  # type: ignore[arg-type]
                raise ConsistencyError(
                    f"stale attempt for exchange {proposal.exchange_id!r}: "
                    f"expected {expected_attempt}, next is "
                    f"{state[_STATE_NEXT]}"
                )
            self._proposals[key] = proposal
            state[_STATE_PENDING] = proposal.proposal_id
            state[_STATE_NEXT] = expected_attempt + 1

    def get_pending(self, exchange_id: str) -> RecoveryProposal:
        with self._lock:
            state = self._state.get(exchange_id)
            pending_id = state.get(_STATE_PENDING) if state else None
            if pending_id is None:
                raise NotFoundError(
                    f"no pending recovery proposal for exchange {exchange_id!r}"
                )
            return self._proposals[(exchange_id, str(pending_id))]

    def get(self, exchange_id: str, proposal_id: str) -> RecoveryProposal:
        with self._lock:
            try:
                return self._proposals[(exchange_id, proposal_id)]
            except KeyError:
                raise NotFoundError(
                    f"proposal not found: {proposal_id!r} "
                    f"in exchange {exchange_id!r}"
                ) from None

    def list_history(self, exchange_id: str) -> tuple[RecoveryProposalSummary, ...]:
        with self._lock:
            return tuple(
                RecoveryProposalSummary.from_proposal(p)
                for p in sorted(
                    (
                        p
                        for (ex, _), p in self._proposals.items()
                        if ex == exchange_id
                    ),
                    key=lambda p: p.attempt,
                )
            )

    def transition_status(
        self,
        exchange_id: str,
        proposal_id: str,
        new_status: RecoveryProposalStatus,
        *,
        expected_status: RecoveryProposalStatus = RecoveryProposalStatus.PENDING,
        clear_pending: bool = True,
        resolved_at: datetime | None = None,
    ) -> RecoveryProposal:
        if not isinstance(new_status, RecoveryProposalStatus):
            raise TypeError(
                f"new_status must be a RecoveryProposalStatus, "
                f"got {type(new_status).__name__}"
            )
        if not isinstance(expected_status, RecoveryProposalStatus):
            raise TypeError(
                f"expected_status must be a RecoveryProposalStatus, "
                f"got {type(expected_status).__name__}"
            )
        resolved = resolved_at if resolved_at is not None else datetime.now(UTC)
        with self._lock:
            key = (exchange_id, proposal_id)
            try:
                current = self._proposals[key]
            except KeyError:
                raise NotFoundError(
                    f"proposal not found: {proposal_id!r} "
                    f"in exchange {exchange_id!r}"
                ) from None
            if current.status is not expected_status:
                raise ConsistencyError(
                    f"proposal {proposal_id!r} is {current.status.value!r}, "
                    f"expected {expected_status.value!r}"
                )
            updated = replace(
                current, status=new_status, resolved_at=resolved
            )
            if clear_pending:
                state = self._state.get(exchange_id)
                if state is None or state[_STATE_PENDING] != proposal_id:
                    raise ConsistencyError(
                        f"pending pointer for exchange {exchange_id!r} "
                        f"does not reference {proposal_id!r}"
                    )
                state[_STATE_PENDING] = None
            self._proposals[key] = updated
            return updated

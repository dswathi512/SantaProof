"""In-memory ParticipantRepository.

All records are keyed by (exchange_id, participant_id), so participants
from different exchanges are fully isolated — the same participant_id may
exist independently in multiple exchanges.
"""

from __future__ import annotations

import threading
from dataclasses import replace

from models import Participant, ParticipantStatus
from repositories.errors import DuplicateError, NotFoundError
from repositories.interfaces import ParticipantRepository


class InMemoryParticipantRepository(ParticipantRepository):
    def __init__(self) -> None:
        self._participants: dict[tuple[str, str], Participant] = {}
        self._lock = threading.RLock()

    def add(self, participant: Participant) -> None:
        if not isinstance(participant, Participant):
            raise TypeError(
                "participant must be a Participant instance, "
                f"got {type(participant).__name__}"
            )
        key = (participant.exchange_id, participant.participant_id)
        with self._lock:
            if key in self._participants:
                raise DuplicateError(
                    f"participant already exists in exchange "
                    f"{participant.exchange_id!r}: {participant.participant_id!r}"
                )
            self._participants[key] = participant

    def get(self, exchange_id: str, participant_id: str) -> Participant:
        with self._lock:
            try:
                return self._participants[(exchange_id, participant_id)]
            except KeyError:
                raise NotFoundError(
                    f"participant not found in exchange {exchange_id!r}: "
                    f"{participant_id!r}"
                ) from None

    def list_by_exchange(self, exchange_id: str) -> tuple[Participant, ...]:
        with self._lock:
            return tuple(
                p
                for (ex, _), p in self._participants.items()
                if ex == exchange_id
            )

    def list_by_user(self, user_id: str) -> tuple[Participant, ...]:
        with self._lock:
            return tuple(
                p
                for p in self._participants.values()
                if p.user_id == user_id
            )

    def update_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> Participant:
        if not isinstance(status, ParticipantStatus):
            raise TypeError(
                f"status must be a ParticipantStatus, got {type(status).__name__}"
            )
        with self._lock:
            key = (exchange_id, participant_id)
            try:
                current = self._participants[key]
            except KeyError:
                raise NotFoundError(
                    f"participant not found in exchange {exchange_id!r}: "
                    f"{participant_id!r}"
                ) from None
            updated = replace(current, participation_status=status)
            self._participants[key] = updated
            return updated

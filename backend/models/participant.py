"""Participant — a user's membership in an exchange.

Participant identity is scoped to an exchange: the same user has a distinct
``participant_id`` per exchange they join.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .common import (
    DomainModel,
    get_field,
    parse_datetime,
    require_datetime,
    require_enum,
    require_text,
)
from .enums import ParticipantStatus


@dataclass(frozen=True)
class Participant(DomainModel):
    participant_id: str
    exchange_id: str
    user_id: str
    participation_status: ParticipantStatus
    joined_at: datetime

    def __post_init__(self) -> None:
        require_text(self.participant_id, "participant_id")
        require_text(self.exchange_id, "exchange_id")
        require_text(self.user_id, "user_id")
        object.__setattr__(
            self,
            "participation_status",
            require_enum(ParticipantStatus, self.participation_status, "participation_status"),
        )
        require_datetime(self.joined_at, "joined_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Participant:
        return cls(
            participant_id=get_field(data, "participant_id"),
            exchange_id=get_field(data, "exchange_id"),
            user_id=get_field(data, "user_id"),
            participation_status=get_field(data, "participation_status"),
            joined_at=parse_datetime(get_field(data, "joined_at"), "joined_at"),
        )

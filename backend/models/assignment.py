"""Assignment — a giver-to-recipient relationship within one generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .common import (
    DomainModel,
    get_field,
    parse_datetime,
    require_datetime,
    require_positive_int,
    require_text,
)


@dataclass(frozen=True)
class Assignment(DomainModel):
    exchange_id: str
    giver_id: str
    recipient_id: str
    generation: int
    created_at: datetime

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.giver_id, "giver_id")
        require_text(self.recipient_id, "recipient_id")
        if self.giver_id == self.recipient_id:
            raise ValueError("assignment cannot be a self-assignment")
        require_positive_int(self.generation, "generation")
        require_datetime(self.created_at, "created_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Assignment:
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            giver_id=get_field(data, "giver_id"),
            recipient_id=get_field(data, "recipient_id"),
            generation=get_field(data, "generation"),
            created_at=parse_datetime(get_field(data, "created_at"), "created_at"),
        )

"""Restriction — a directed forbidden assignment.

``giver_id -> recipient_id`` forbids that giver from being matched to that
recipient. It does NOT imply the reverse direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import DomainModel, get_field, require_text


@dataclass(frozen=True)
class Restriction(DomainModel):
    exchange_id: str
    giver_id: str
    recipient_id: str

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.giver_id, "giver_id")
        require_text(self.recipient_id, "recipient_id")
        if self.giver_id == self.recipient_id:
            raise ValueError("restriction cannot target the giver itself")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Restriction:
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            giver_id=get_field(data, "giver_id"),
            recipient_id=get_field(data, "recipient_id"),
        )

"""User — a registered application account."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .common import (
    DomainModel,
    get_field,
    parse_datetime,
    require_datetime,
    require_text,
)


@dataclass(frozen=True)
class User(DomainModel):
    user_id: str
    email: str
    display_name: str
    created_at: datetime

    def __post_init__(self) -> None:
        require_text(self.user_id, "user_id")
        require_text(self.email, "email")
        if "@" not in self.email:
            raise ValueError("email must be a valid email address")
        require_text(self.display_name, "display_name")
        require_datetime(self.created_at, "created_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> User:
        return cls(
            user_id=get_field(data, "user_id"),
            email=get_field(data, "email"),
            display_name=get_field(data, "display_name"),
            created_at=parse_datetime(get_field(data, "created_at"), "created_at"),
        )

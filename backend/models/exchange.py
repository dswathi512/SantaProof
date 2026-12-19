"""Exchange — one Secret Santa event."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .common import (
    DomainModel,
    get_field,
    parse_date,
    parse_datetime,
    require_amount,
    require_currency,
    require_date,
    require_datetime,
    require_enum,
    require_positive_int,
    require_text,
)
from .enums import ExchangeStatus, OrganizerParticipationMode


@dataclass(frozen=True)
class Exchange(DomainModel):
    exchange_id: str
    organizer_id: str
    name: str
    budget_amount: float
    currency: str
    exchange_date: date
    status: ExchangeStatus
    version: int
    created_at: datetime
    organizer_mode: OrganizerParticipationMode = OrganizerParticipationMode.ORGANIZER_ONLY
    active_generation: int | None = None
    roster_version: int = 0

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.organizer_id, "organizer_id")
        require_text(self.name, "name")
        object.__setattr__(
            self, "budget_amount", require_amount(self.budget_amount, "budget_amount")
        )
        object.__setattr__(self, "currency", require_currency(self.currency))
        require_date(self.exchange_date, "exchange_date")
        object.__setattr__(
            self, "status", require_enum(ExchangeStatus, self.status, "status")
        )
        require_positive_int(self.version, "version")
        require_datetime(self.created_at, "created_at")
        object.__setattr__(
            self,
            "organizer_mode",
            require_enum(
                OrganizerParticipationMode, self.organizer_mode, "organizer_mode"
            ),
        )
        if self.active_generation is not None:
            require_positive_int(self.active_generation, "active_generation")
        if (
            isinstance(self.roster_version, bool)
            or not isinstance(self.roster_version, int)
            or self.roster_version < 0
        ):
            raise ValueError(
                f"roster_version must be a non-negative integer, "
                f"got {self.roster_version!r}"
            )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Exchange:
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            organizer_id=get_field(data, "organizer_id"),
            name=get_field(data, "name"),
            budget_amount=get_field(data, "budget_amount"),
            currency=get_field(data, "currency"),
            exchange_date=parse_date(get_field(data, "exchange_date"), "exchange_date"),
            status=get_field(data, "status"),
            version=get_field(data, "version"),
            created_at=parse_datetime(get_field(data, "created_at"), "created_at"),
            organizer_mode=data.get(
                "organizer_mode", OrganizerParticipationMode.ORGANIZER_ONLY
            ),
            active_generation=data.get("active_generation"),
            roster_version=data.get("roster_version", 0),
        )

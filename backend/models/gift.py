"""GiftProgress — a giver's gift progress for their current assignment.

Purchase status alone does NOT imply a purchased gift is transferable or
compatible with another recipient; transferability and category metadata
are tracked separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import (
    DomainModel,
    get_field,
    require_bool,
    require_enum,
    require_optional_str_list,
    require_optional_text,
    require_text,
)
from .enums import GiftStatus, GiftTransferability


@dataclass(frozen=True)
class GiftProgress(DomainModel):
    exchange_id: str
    giver_id: str
    status: GiftStatus
    transferability: GiftTransferability | None = None
    category: str | None = None
    compatible_categories: list[str] | None = None
    personalized: bool | None = None

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.giver_id, "giver_id")
        object.__setattr__(self, "status", require_enum(GiftStatus, self.status, "status"))
        if self.transferability is not None:
            object.__setattr__(
                self,
                "transferability",
                require_enum(
                    GiftTransferability, self.transferability, "transferability"
                ),
            )
        object.__setattr__(self, "category", require_optional_text(self.category, "category"))
        object.__setattr__(
            self,
            "compatible_categories",
            require_optional_str_list(self.compatible_categories, "compatible_categories"),
        )
        if self.personalized is not None:
            require_bool(self.personalized, "personalized")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GiftProgress:
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            giver_id=get_field(data, "giver_id"),
            status=get_field(data, "status"),
            transferability=data.get("transferability"),
            category=data.get("category"),
            compatible_categories=data.get("compatible_categories"),
            personalized=data.get("personalized"),
        )

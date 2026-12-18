"""Wishlist — a participant's gift preferences."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .common import (
    DomainModel,
    get_field,
    parse_datetime,
    require_datetime,
    require_optional_amount,
    require_optional_text,
    require_text,
)


@dataclass(frozen=True)
class WishlistItem(DomainModel):
    item_id: str
    title: str
    description: str | None = None
    category: str | None = None
    url: str | None = None
    estimated_price: float | None = None

    def __post_init__(self) -> None:
        require_text(self.item_id, "item_id")
        require_text(self.title, "title")
        object.__setattr__(
            self, "description", require_optional_text(self.description, "description")
        )
        object.__setattr__(self, "category", require_optional_text(self.category, "category"))
        object.__setattr__(self, "url", require_optional_text(self.url, "url"))
        object.__setattr__(
            self,
            "estimated_price",
            require_optional_amount(self.estimated_price, "estimated_price"),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WishlistItem:
        return cls(
            item_id=get_field(data, "item_id"),
            title=get_field(data, "title"),
            description=data.get("description"),
            category=data.get("category"),
            url=data.get("url"),
            estimated_price=data.get("estimated_price"),
        )


@dataclass(frozen=True)
class Wishlist(DomainModel):
    wishlist_id: str
    participant_id: str
    items: list[WishlistItem]
    updated_at: datetime

    def __post_init__(self) -> None:
        require_text(self.wishlist_id, "wishlist_id")
        require_text(self.participant_id, "participant_id")
        if not isinstance(self.items, (list, tuple)):
            raise ValueError("items must be a list of WishlistItem")
        items = [
            item if isinstance(item, WishlistItem) else WishlistItem(**item)
            for item in self.items
        ]
        seen: set[str] = set()
        for item in items:
            if item.item_id in seen:
                raise ValueError(f"duplicate wishlist item_id: {item.item_id!r}")
            seen.add(item.item_id)
        object.__setattr__(self, "items", items)
        require_datetime(self.updated_at, "updated_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Wishlist:
        return cls(
            wishlist_id=get_field(data, "wishlist_id"),
            participant_id=get_field(data, "participant_id"),
            items=get_field(data, "items"),
            updated_at=parse_datetime(get_field(data, "updated_at"), "updated_at"),
        )

"""Notification — an in-app, participant-safe alert.

Notifications are keyed by ``(user_id, notification_id)`` and are
created only AFTER the state change they describe has committed
(e.g. a recovery generation activation). ``notification_id`` is
deterministic per (exchange, generation, kind) so retries and
duplicate activations cannot create duplicates.

A notification never contains assignment mappings, recipient
identities, gift status or recovery diagnostics — only the kind of
event, the exchange it belongs to and the generation it refers to.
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
    require_positive_int,
    require_text,
)
from .enums import NotificationKind


@dataclass(frozen=True)
class Notification(DomainModel):
    notification_id: str
    user_id: str
    exchange_id: str
    kind: NotificationKind
    generation: int
    created_at: datetime
    read_at: datetime | None = None

    def __post_init__(self) -> None:
        require_text(self.notification_id, "notification_id")
        require_text(self.user_id, "user_id")
        require_text(self.exchange_id, "exchange_id")
        object.__setattr__(
            self, "kind", require_enum(NotificationKind, self.kind, "kind")
        )
        require_positive_int(self.generation, "generation")
        require_datetime(self.created_at, "created_at")
        if self.read_at is not None:
            require_datetime(self.read_at, "read_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Notification:
        return cls(
            notification_id=get_field(data, "notification_id"),
            user_id=get_field(data, "user_id"),
            exchange_id=get_field(data, "exchange_id"),
            kind=get_field(data, "kind"),
            generation=get_field(data, "generation"),
            created_at=parse_datetime(get_field(data, "created_at")),
            read_at=(
                parse_datetime(get_field(data, "read_at"))
                if data.get("read_at") is not None
                else None
            ),
        )

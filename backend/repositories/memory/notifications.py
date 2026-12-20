"""In-memory NotificationRepository.

Keyed by ``(user_id, notification_id)``. ``add`` raises
``DuplicateError`` on an existing pair so callers can treat retries
as already-delivered.
"""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, datetime

from models import Notification
from repositories.errors import DuplicateError, NotFoundError
from repositories.interfaces import NotificationRepository


def _copy(n: Notification) -> Notification:
    return n


class InMemoryNotificationRepository(NotificationRepository):
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Notification] = {}
        self._lock = threading.RLock()

    def add(self, notification: Notification) -> None:
        if not isinstance(notification, Notification):
            raise TypeError(
                "notification must be a Notification instance, "
                f"got {type(notification).__name__}"
            )
        key = (notification.user_id, notification.notification_id)
        with self._lock:
            if key in self._items:
                raise DuplicateError(
                    f"notification {notification.notification_id!r} already "
                    f"exists for user {notification.user_id!r}"
                )
            self._items[key] = _copy(notification)

    def list_for_user(self, user_id: str) -> tuple[Notification, ...]:
        with self._lock:
            items = [
                _copy(n)
                for (uid, _), n in self._items.items()
                if uid == user_id
            ]
        items.sort(key=lambda n: n.created_at, reverse=True)
        return tuple(items)

    def mark_read(
        self, user_id: str, notification_id: str
    ) -> Notification:
        key = (user_id, notification_id)
        with self._lock:
            try:
                existing = self._items[key]
            except KeyError:
                raise NotFoundError(
                    f"notification {notification_id!r} not found for user "
                    f"{user_id!r}"
                ) from None
            if existing.read_at is not None:
                return _copy(existing)
            updated = replace(existing, read_at=datetime.now(UTC))
            self._items[key] = updated
            return _copy(updated)

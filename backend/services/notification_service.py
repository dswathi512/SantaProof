"""Notification application service.

Thin actor-scoped facade over ``NotificationRepository``: users can
only ever list and mark-read their OWN notifications (the repository
is keyed by ``user_id`` resolved from the JWT identity — no
client-supplied user IDs are accepted). There is deliberately no
organizer or cross-user read path, so alert delivery/read state can
never leak to other participants or the organizer.
"""

from __future__ import annotations

from repositories import NotificationRepository


class NotificationService:
    def __init__(self, *, notifications: NotificationRepository) -> None:
        self._notifications = notifications

    def list_mine(self, *, actor_user_id: str) -> tuple:
        """The caller's notifications, newest first."""
        return self._notifications.list_for_user(actor_user_id)

    def mark_read(
        self, notification_id: str, *, actor_user_id: str
    ):
        """Mark the caller's own notification read. A notification ID
        belonging to another user simply does not exist under the
        caller's key — ``NotFoundError`` (404), never a leak."""
        return self._notifications.mark_read(actor_user_id, notification_id)

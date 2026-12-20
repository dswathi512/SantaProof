"""DynamoDB NotificationRepository.

Table ``{prefix}Notifications``: HASH ``user_id``, RANGE
``notification_id``. ``notification_id`` is deterministic per event
(``{exchange_id}:{generation}:assignment_updated``) so ``add`` is
idempotent via ``attribute_not_exists``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from models import Notification
from repositories.errors import DuplicateError, NotFoundError
from repositories.interfaces import NotificationRepository

from ._serde import decode, encode


class DynamoNotificationRepository(NotificationRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, notification: Notification) -> None:
        if not isinstance(notification, Notification):
            raise TypeError(
                "notification must be a Notification instance, "
                f"got {type(notification).__name__}"
            )
        try:
            self._table.put_item(
                Item=encode(notification.to_dict()),
                ConditionExpression=(
                    "attribute_not_exists(user_id) AND "
                    "attribute_not_exists(notification_id)"
                ),
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == (
                "ConditionalCheckFailedException"
            ):
                raise DuplicateError(
                    f"notification {notification.notification_id!r} already "
                    f"exists for user {notification.user_id!r}"
                ) from exc
            raise

    def list_for_user(self, user_id: str) -> tuple[Notification, ...]:
        items: list[Notification] = []
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": "user_id = :uid",
            "ExpressionAttributeValues": {":uid": user_id},
        }
        while True:
            resp = self._table.query(**kwargs)
            items.extend(
                Notification.from_dict(decode(item))
                for item in resp.get("Items", [])
            )
            last = resp.get("LastEvaluatedKey")
            if not last:
                break
            kwargs["ExclusiveStartKey"] = last
        items.sort(key=lambda n: n.created_at, reverse=True)
        return tuple(items)

    def mark_read(
        self, user_id: str, notification_id: str
    ) -> Notification:
        try:
            resp = self._table.update_item(
                Key={"user_id": user_id, "notification_id": notification_id},
                UpdateExpression="SET read_at = :now",
                ConditionExpression="attribute_exists(user_id)",
                ExpressionAttributeValues={
                    ":now": datetime.now(UTC).isoformat()
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == (
                "ConditionalCheckFailedException"
            ):
                raise NotFoundError(
                    f"notification {notification_id!r} not found for user "
                    f"{user_id!r}"
                ) from exc
            raise
        return Notification.from_dict(decode(resp["Attributes"]))

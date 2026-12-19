"""DynamoDB UserRepository."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import User

from ..errors import DuplicateError, NotFoundError
from ..interfaces import UserRepository
from ._serde import encode, item_to_model


class DynamoUserRepository(UserRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, user: User) -> None:
        if not isinstance(user, User):
            raise TypeError(
                f"user must be a User instance, got {type(user).__name__}"
            )
        try:
            self._table.put_item(
                Item=encode(user.to_dict()),
                ConditionExpression="attribute_not_exists(user_id)",
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise DuplicateError(
                    f"user already exists: {user.user_id!r}"
                ) from exc
            raise

    def get(self, user_id: str) -> User:
        response = self._table.get_item(
            Key={"user_id": user_id}, ConsistentRead=True
        )
        item = response.get("Item")
        if item is None:
            raise NotFoundError(f"user not found: {user_id!r}")
        return item_to_model(item, User)

    def exists(self, user_id: str) -> bool:
        response = self._table.get_item(
            Key={"user_id": user_id},
            ProjectionExpression="user_id",
            ConsistentRead=True,
        )
        return "Item" in response


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

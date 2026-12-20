"""DynamoDB RestrictionRepository.

Restrictions are directed. The sort key is ``giver_id#recipient_id``
so the identical directed pair maps to exactly one item; the reverse
direction is a distinct, allowed record.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import Restriction

from ..errors import DuplicateError, NotFoundError
from ..interfaces import RestrictionRepository
from ._serde import encode, item_to_model, query_all


def pair_key(giver_id: str, recipient_id: str) -> str:
    return f"{giver_id}#{recipient_id}"


class DynamoRestrictionRepository(RestrictionRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, restriction: Restriction) -> None:
        if not isinstance(restriction, Restriction):
            raise TypeError(
                "restriction must be a Restriction instance, "
                f"got {type(restriction).__name__}"
            )
        item = encode(restriction.to_dict())
        item["pair_key"] = pair_key(
            restriction.giver_id, restriction.recipient_id
        )
        try:
            self._table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(pair_key)",
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise DuplicateError(
                    f"restriction already exists: {restriction.giver_id!r} -> "
                    f"{restriction.recipient_id!r} in exchange "
                    f"{restriction.exchange_id!r}"
                ) from exc
            raise

    def list_by_exchange(self, exchange_id: str) -> tuple[Restriction, ...]:
        items = query_all(
            self._table,
            KeyConditionExpression="exchange_id = :exchange_id",
            ExpressionAttributeValues={":exchange_id": exchange_id},
            ConsistentRead=True,
        )
        return tuple(item_to_model(item, Restriction) for item in items)

    def delete(
        self, exchange_id: str, giver_id: str, recipient_id: str
    ) -> None:
        response = self._table.delete_item(
            Key={
                "exchange_id": exchange_id,
                "pair_key": pair_key(giver_id, recipient_id),
            },
            ReturnValues="ALL_OLD",
        )
        if "Attributes" not in response:
            raise NotFoundError(
                f"restriction not found: {giver_id!r} -> {recipient_id!r} "
                f"in exchange {exchange_id!r}"
            )


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

"""DynamoDB GiftProgressRepository.

Natural key is (exchange_id, giver_id): ``save`` upserts, ``get``
raises ``NotFoundError`` for unknown givers.
"""

from __future__ import annotations

from typing import Any

from models import GiftProgress

from ..errors import NotFoundError
from ..interfaces import GiftProgressRepository
from ._serde import encode, item_to_model, query_all


class DynamoGiftProgressRepository(GiftProgressRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def save(self, gift_progress: GiftProgress) -> None:
        if not isinstance(gift_progress, GiftProgress):
            raise TypeError(
                "gift_progress must be a GiftProgress instance, "
                f"got {type(gift_progress).__name__}"
            )
        self._table.put_item(Item=encode(gift_progress.to_dict()))

    def get(self, exchange_id: str, giver_id: str) -> GiftProgress:
        response = self._table.get_item(
            Key={"exchange_id": exchange_id, "giver_id": giver_id},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            raise NotFoundError(
                f"gift progress not found for giver {giver_id!r} "
                f"in exchange {exchange_id!r}"
            )
        return item_to_model(item, GiftProgress)

    def list_by_exchange(self, exchange_id: str) -> tuple[GiftProgress, ...]:
        items = query_all(
            self._table,
            KeyConditionExpression="exchange_id = :exchange_id",
            ExpressionAttributeValues={":exchange_id": exchange_id},
            ConsistentRead=True,
        )
        return tuple(item_to_model(item, GiftProgress) for item in items)

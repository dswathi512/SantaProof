"""DynamoDB WishlistRepository.

``Wishlist`` has no ``exchange_id`` field, so the owning
ParticipantRepository is consulted to verify exchange membership —
same contract as the in-memory implementation.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import Wishlist

from ..errors import NotFoundError
from ..interfaces import ParticipantRepository, WishlistRepository
from ._serde import encode, item_to_model, query_all


class DynamoWishlistRepository(WishlistRepository):
    def __init__(
        self, table: Any, participants: ParticipantRepository
    ) -> None:
        self._table = table
        self._participants = participants

    def save(self, wishlist: Wishlist, exchange_id: str) -> None:
        if not isinstance(wishlist, Wishlist):
            raise TypeError(
                f"wishlist must be a Wishlist instance, "
                f"got {type(wishlist).__name__}"
            )
        # Raises NotFoundError if the participant is unknown in this
        # exchange.
        self._participants.get(exchange_id, wishlist.participant_id)
        item = encode(wishlist.to_dict())
        item["exchange_id"] = exchange_id
        self._table.put_item(Item=item)

    def get_for_participant(
        self, exchange_id: str, participant_id: str
    ) -> Wishlist:
        response = self._table.get_item(
            Key={
                "exchange_id": exchange_id,
                "participant_id": participant_id,
            },
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            raise NotFoundError(
                f"wishlist not found for participant {participant_id!r} "
                f"in exchange {exchange_id!r}"
            )
        return item_to_model(item, Wishlist)

    def delete(self, exchange_id: str, participant_id: str) -> None:
        try:
            self._table.delete_item(
                Key={
                    "exchange_id": exchange_id,
                    "participant_id": participant_id,
                },
                ConditionExpression=(
                    "attribute_exists(exchange_id) AND "
                    "attribute_exists(participant_id)"
                ),
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise NotFoundError(
                    f"wishlist not found for participant {participant_id!r} "
                    f"in exchange {exchange_id!r}"
                ) from exc
            raise

    def list_by_exchange(self, exchange_id: str) -> tuple[Wishlist, ...]:
        items = query_all(
            self._table,
            KeyConditionExpression="exchange_id = :exchange_id",
            ExpressionAttributeValues={":exchange_id": exchange_id},
            ConsistentRead=True,
        )
        return tuple(item_to_model(item, Wishlist) for item in items)


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

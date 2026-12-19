"""DynamoDB ExchangeRepository."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import Exchange

from ..errors import (
    DuplicateError,
    NotFoundError,
    VersionConflictError,
)
from ..interfaces import ExchangeRepository
from ._serde import encode, item_to_model, query_all
from .tables import ORGANIZER_GSI, ORGANIZER_GSI_KEY


class DynamoExchangeRepository(ExchangeRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, exchange: Exchange) -> None:
        if not isinstance(exchange, Exchange):
            raise TypeError(
                f"exchange must be an Exchange instance, "
                f"got {type(exchange).__name__}"
            )
        try:
            self._table.put_item(
                Item=encode(exchange.to_dict()),
                ConditionExpression="attribute_not_exists(exchange_id)",
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise DuplicateError(
                    f"exchange already exists: {exchange.exchange_id!r}"
                ) from exc
            raise

    def get(self, exchange_id: str) -> Exchange:
        response = self._table.get_item(
            Key={"exchange_id": exchange_id}, ConsistentRead=True
        )
        item = response.get("Item")
        if item is None:
            raise NotFoundError(f"exchange not found: {exchange_id!r}")
        return item_to_model(item, Exchange)

    def update(
        self,
        exchange: Exchange,
        *,
        expected_version: int | None = None,
        expected_roster_version: int | None = None,
    ) -> None:
        if not isinstance(exchange, Exchange):
            raise TypeError(
                f"exchange must be an Exchange instance, "
                f"got {type(exchange).__name__}"
            )
        condition = "attribute_exists(exchange_id)"
        values: dict[str, Any] = {}
        names: dict[str, str] = {}
        if expected_version is not None:
            condition += " AND #v = :expected_version"
            names["#v"] = "version"
            values[":expected_version"] = expected_version
        if expected_roster_version is not None:
            condition += " AND roster_version = :expected_roster_version"
            values[":expected_roster_version"] = expected_roster_version
        kwargs: dict[str, Any] = {
            "Item": encode(exchange.to_dict()),
            "ConditionExpression": condition,
        }
        if names:
            kwargs["ExpressionAttributeNames"] = names
        if values:
            kwargs["ExpressionAttributeValues"] = values
        try:
            self._table.put_item(**kwargs)
        except ClientError as exc:
            if not _is_conditional_failure(exc):
                raise
            # Distinguish missing record from version conflict.
            try:
                self.get(exchange.exchange_id)
            except NotFoundError:
                raise NotFoundError(
                    f"exchange not found: {exchange.exchange_id!r}"
                ) from exc
            raise VersionConflictError(
                f"exchange {exchange.exchange_id!r} version conflict: "
                f"expected {expected_version}"
            ) from exc

    def list_by_organizer(self, organizer_id: str) -> tuple[Exchange, ...]:
        # GSIs are always eventually consistent — ConsistentRead is
        # not a valid parameter on index queries.
        items = query_all(
            self._table,
            IndexName=ORGANIZER_GSI,
            KeyConditionExpression=f"{ORGANIZER_GSI_KEY} = :organizer_id",
            ExpressionAttributeValues={":organizer_id": organizer_id},
        )
        return tuple(item_to_model(item, Exchange) for item in items)


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

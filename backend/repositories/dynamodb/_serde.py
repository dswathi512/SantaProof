"""Shared DynamoDB serialization and query helpers."""

from __future__ import annotations

import base64
import json
from decimal import Decimal
from typing import Any

from boto3.dynamodb.types import TypeSerializer


def encode(value: Any) -> Any:
    """Convert a Python value into DynamoDB-attribute-safe types.

    floats become ``Decimal`` (DynamoDB rejects binary floats), tuples
    become lists, and everything else passes through ``TypeSerializer``
    semantics via boto3's resource layer.
    """
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, int):
        return value
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def decode(value: Any) -> Any:
    """Convert DynamoDB-returned values back to plain Python types.

    ``Decimal`` becomes ``int`` when integral (so ``version``,
    ``generation`` etc. round-trip as ints) and ``float`` otherwise.
    """
    if isinstance(value, dict):
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def item_to_model(item: dict[str, Any], model_cls: type) -> Any:
    return model_cls.from_dict(decode(item))


_type_serializer = TypeSerializer()


def item_size_bytes(item: dict[str, Any]) -> int:
    """Conservatively estimate a DynamoDB item's stored size in bytes.

    Serializes through boto3's ``TypeSerializer`` — the same conversion
    ``PutItem`` performs — so the measurement includes AttributeValue
    type wrappers, attribute names, nested map keys and all metadata,
    matching how DynamoDB accounts item size. Binary values are
    measured as base64 (larger than their raw byte length), keeping
    the estimate conservative.
    """
    attribute_value = _type_serializer.serialize(item)

    def _default(value: Any) -> Any:
        if isinstance(value, (bytes, bytearray)):
            return base64.b64encode(bytes(value)).decode("ascii")
        return str(value)

    return len(
        json.dumps(attribute_value, default=_default).encode("utf-8")
    )


def query_all(table: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """Run a Query and follow pagination until exhausted."""
    items: list[dict[str, Any]] = []
    while True:
        response = table.query(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        kwargs["ExclusiveStartKey"] = last_key


def conditional_check_failed(exc: Exception) -> bool:
    """True when a ClientError is a failed condition expression."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    return response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

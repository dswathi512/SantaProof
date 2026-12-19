"""DynamoDB AssignmentRepository with KMS envelope encryption.

Item layout in the ``Assignments`` table (HASH ``exchange_id``,
RANGE ``sort_key``):

- ONE item per generation: ``sort_key = gen#<generation:010d>``,
  holding ``records`` — a map of ``giver_id -> enc`` where each ``enc``
  is an independent AES-256-GCM envelope produced by
  ``security.EnvelopeCipher.encrypt_assignment`` (per-generation KMS
  data key, unique nonce, AAD binding exchange/generation/giver).

A generation is a single DynamoDB item, so ``replace_generation`` is
one atomic ``PutItem``: concurrent replacements cannot interleave
records (last writer wins with a COMPLETE generation), no Delete
actions are needed, and the 100-action transaction limit is
irrelevant. The bound becomes the 400 KB item-size limit, guarded
below. ``get_for_giver`` projects only the requested giver's entry;
``get_for_recipient`` reads the item and filters after decryption —
no GSI and no reciprocal records. Per-giver KMS envelope encryption
is unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from botocore.exceptions import ClientError

from models import Assignment
from security import DecryptionError, EnvelopeCipher

from ..errors import ConsistencyError, NotFoundError
from ..interfaces import AssignmentRepository
from ..memory.assignments import InMemoryAssignmentRepository
from ._serde import decode, encode, item_size_bytes, query_all

# DynamoDB item limit is 400 KB; keep a safety margin for key attrs.
_MAX_ITEM_BYTES = 350_000


def _gen_key(generation: int) -> str:
    return f"gen#{generation:010d}"


class DynamoAssignmentRepository(AssignmentRepository):
    def __init__(self, table: Any, cipher: EnvelopeCipher) -> None:
        if cipher is None:
            raise ValueError("cipher is required for encrypted storage")
        self._table = table
        self._cipher = cipher

    def replace_generation(
        self,
        exchange_id: str,
        generation: int,
        assignments: Iterable[Assignment],
    ) -> None:
        if not isinstance(generation, int) or isinstance(generation, bool) \
                or generation < 1:
            raise ValueError(
                f"generation must be a positive integer, got {generation!r}"
            )
        assignment_list = list(assignments)
        # Same whole-generation validation as the in-memory repository.
        InMemoryAssignmentRepository._validate(
            exchange_id, generation, assignment_list
        )

        records: dict[str, Any] = {}
        for a in assignment_list:
            records[a.giver_id] = self._cipher.encrypt_assignment(
                exchange_id=exchange_id,
                generation=generation,
                giver_id=a.giver_id,
                payload=a.to_dict(),
            )
        item = encode(
            {
                "exchange_id": exchange_id,
                "sort_key": _gen_key(generation),
                "generation": generation,
                "count": len(assignment_list),
                "records": records,
            }
        )
        if item_size_bytes(item) > _MAX_ITEM_BYTES:
            raise ConsistencyError(
                f"generation {generation} for exchange {exchange_id!r} "
                "exceeds the DynamoDB item-size limit"
            )
        try:
            # Single atomic PutItem — the whole generation is one item,
            # so concurrent replacements can never interleave records.
            self._table.put_item(Item=item)
        except ClientError as exc:
            raise ConsistencyError(
                f"failed to store generation {generation} "
                f"for exchange {exchange_id!r}"
            ) from exc

    def get_generation(
        self, exchange_id: str, generation: int
    ) -> tuple[Assignment, ...]:
        item = self._get_item(exchange_id, generation)
        if item is None:
            raise NotFoundError(
                f"no assignments for exchange {exchange_id!r} "
                f"generation {generation}"
            )
        records = decode(item.get("records")) or {}
        return tuple(
            self._decrypt(exchange_id, generation, giver_id, enc)
            for giver_id, enc in sorted(records.items())
        )

    def get_for_giver(
        self, exchange_id: str, generation: int, giver_id: str
    ) -> Assignment | None:
        # Project only this giver's encrypted entry — other records are
        # never fetched, let alone decrypted.
        response = self._table.get_item(
            Key={
                "exchange_id": exchange_id,
                "sort_key": _gen_key(generation),
            },
            ProjectionExpression="records.#giver",
            ExpressionAttributeNames={"#giver": giver_id},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            return None
        records = item.get("records") or {}
        enc = records.get(giver_id)
        if enc is None:
            return None
        return self._decrypt(exchange_id, generation, giver_id, enc)

    def get_for_recipient(
        self, exchange_id: str, generation: int, recipient_id: str
    ) -> Assignment | None:
        item = self._get_item(exchange_id, generation)
        if item is None:
            return None
        records = decode(item.get("records")) or {}
        matches = []
        for giver_id, enc in records.items():
            assignment = self._decrypt(exchange_id, generation, giver_id, enc)
            if assignment.recipient_id == recipient_id:
                matches.append(assignment)
        if len(matches) > 1:
            raise ConsistencyError(
                f"multiple assignments target recipient {recipient_id!r} "
                f"in exchange {exchange_id!r} generation {generation}"
            )
        return matches[0] if matches else None

    def list_generations(self, exchange_id: str) -> tuple[int, ...]:
        items = query_all(
            self._table,
            KeyConditionExpression=(
                "exchange_id = :exchange_id AND begins_with(sort_key, :prefix)"
            ),
            ExpressionAttributeValues={
                ":exchange_id": exchange_id,
                ":prefix": "gen#",
            },
            ProjectionExpression="generation",
            ConsistentRead=True,
        )
        return tuple(sorted(int(item["generation"]) for item in items))

    # -- internals -------------------------------------------------------------

    def _get_item(
        self, exchange_id: str, generation: int
    ) -> dict[str, Any] | None:
        response = self._table.get_item(
            Key={
                "exchange_id": exchange_id,
                "sort_key": _gen_key(generation),
            },
            ConsistentRead=True,
        )
        return response.get("Item")

    def _decrypt(
        self,
        exchange_id: str,
        generation: int,
        giver_id: str,
        enc: Any,
    ) -> Assignment:
        enc = decode(enc)
        if not isinstance(enc, dict):
            raise ConsistencyError(
                f"malformed assignment record in exchange {exchange_id!r} "
                f"generation {generation}"
            )
        try:
            payload = self._cipher.decrypt_assignment(
                exchange_id=exchange_id,
                generation=generation,
                giver_id=giver_id,
                meta=enc,
            )
        except DecryptionError as exc:
            raise ConsistencyError(
                f"assignment record could not be decrypted for exchange "
                f"{exchange_id!r} generation {generation}"
            ) from exc
        return Assignment.from_dict(payload)

"""DynamoDB ParticipantRepository."""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import Participant, ParticipantStatus

from ..errors import DuplicateError, NotFoundError
from ..interfaces import ParticipantRepository
from ._serde import encode, item_to_model, query_all


class DynamoParticipantRepository(ParticipantRepository):
    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, participant: Participant) -> None:
        if not isinstance(participant, Participant):
            raise TypeError(
                "participant must be a Participant instance, "
                f"got {type(participant).__name__}"
            )
        try:
            self._table.put_item(
                Item=encode(participant.to_dict()),
                ConditionExpression=(
                    "attribute_not_exists(exchange_id) AND "
                    "attribute_not_exists(participant_id)"
                ),
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise DuplicateError(
                    f"participant already exists in exchange "
                    f"{participant.exchange_id!r}: "
                    f"{participant.participant_id!r}"
                ) from exc
            raise

    def get(self, exchange_id: str, participant_id: str) -> Participant:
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
                f"participant not found in exchange {exchange_id!r}: "
                f"{participant_id!r}"
            )
        return item_to_model(item, Participant)

    def list_by_exchange(self, exchange_id: str) -> tuple[Participant, ...]:
        items = query_all(
            self._table,
            KeyConditionExpression="exchange_id = :exchange_id",
            ExpressionAttributeValues={":exchange_id": exchange_id},
            ConsistentRead=True,
        )
        return tuple(item_to_model(item, Participant) for item in items)

    def list_by_user(self, user_id: str) -> tuple[Participant, ...]:
        items = query_all(
            self._table,
            IndexName="UserIdIndex",
            KeyConditionExpression="user_id = :user_id",
            ExpressionAttributeValues={":user_id": user_id},
            # GSIs are always eventually consistent — ConsistentRead is
            # not supported on index queries.
        )
        return tuple(item_to_model(item, Participant) for item in items)

    def update_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> Participant:
        if not isinstance(status, ParticipantStatus):
            raise TypeError(
                f"status must be a ParticipantStatus, "
                f"got {type(status).__name__}"
            )
        try:
            response = self._table.update_item(
                Key={
                    "exchange_id": exchange_id,
                    "participant_id": participant_id,
                },
                UpdateExpression="SET participation_status = :status",
                ConditionExpression=(
                    "attribute_exists(exchange_id) AND "
                    "attribute_exists(participant_id)"
                ),
                ExpressionAttributeValues={":status": status.value},
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if _is_conditional_failure(exc):
                raise NotFoundError(
                    f"participant not found in exchange {exchange_id!r}: "
                    f"{participant_id!r}"
                ) from exc
            raise
        return item_to_model(response["Attributes"], Participant)


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }

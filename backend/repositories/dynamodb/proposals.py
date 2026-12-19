"""DynamoDB PendingRecoveryRepository with KMS envelope encryption.

Table ``RecoveryProposals``: HASH ``exchange_id``, RANGE ``proposal_id``.

- Proposal items use ``proposal_id = "r" + attempt zero-padded to 4``
  (``r0001``, ``r0002``, ...). Ordering is by the numeric ``attempt``
  attribute, so lexical sort-key ordering is never relied upon.
- A singleton ``STATE`` item per exchange holds ``pending_proposal_id``
  (absent when no proposal is pending — cleared via ``REMOVE``) and
  ``next_attempt``.

Sensitive plan fields (the assignment mapping and its assessments)
are stored only inside an ``enc`` payload encrypted under a
proposal-scoped KMS data key. Lifecycle metadata, the organizer-safe
``RecoveryResult`` and the roster signature stay plaintext so that
conditional updates, staleness checks and history listing never
require decryption.

Creation and terminal transitions are ``TransactWriteItems`` so the
proposal write, the pending-slot claim and the attempt counter are
atomic. This is proposal persistence only — generation-activation
transactions are a later checkpoint.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from models import (
    RecoveryProposal,
    RecoveryProposalStatus,
    RecoveryProposalSummary,
)
from security import DecryptionError, EnvelopeCipher

from ..errors import ConsistencyError, DuplicateError, NotFoundError
from ..interfaces import PendingRecoveryRepository
from ._serde import decode, encode, query_all

STATE_KEY = "STATE"
_STATE_ENTITY = "proposal_state"

# Fields that constitute the private plan payload — everything else on
# RecoveryProposal is lifecycle or organizer-safe metadata.
_SENSITIVE_FIELDS = (
    "plan_generation",
    "assignments",
    "changed_count",
    "privacy_risk",
    "purchase_disruption",
    "gift_issues",
    "privacy_exceptions",
    "requires_organizer_approval",
)


def proposal_id_for_attempt(attempt: int) -> str:
    return f"r{attempt:04d}"


class DynamoPendingRecoveryRepository(PendingRecoveryRepository):
    def __init__(self, table: Any, cipher: EnvelopeCipher) -> None:
        if cipher is None:
            raise ValueError("cipher is required for encrypted storage")
        self._table = table
        self._cipher = cipher
        self._client = table.meta.client

    # -- reads ---------------------------------------------------------------

    def next_attempt(self, exchange_id: str) -> int:
        response = self._table.get_item(
            Key={"exchange_id": exchange_id, "proposal_id": STATE_KEY},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            return 1
        return int(item["next_attempt"])

    def get_pending(self, exchange_id: str) -> RecoveryProposal:
        response = self._table.get_item(
            Key={"exchange_id": exchange_id, "proposal_id": STATE_KEY},
            ConsistentRead=True,
        )
        item = response.get("Item")
        pending_id = item.get("pending_proposal_id") if item else None
        if pending_id is None:
            raise NotFoundError(
                f"no pending recovery proposal for exchange {exchange_id!r}"
            )
        return self.get(exchange_id, str(pending_id))

    def get(self, exchange_id: str, proposal_id: str) -> RecoveryProposal:
        item = self._get_item(exchange_id, proposal_id)
        if item is None:
            raise NotFoundError(
                f"proposal not found: {proposal_id!r} "
                f"in exchange {exchange_id!r}"
            )
        return self._proposal_from_item(item)

    def list_history(self, exchange_id: str) -> tuple[RecoveryProposalSummary, ...]:
        """List metadata-only summaries WITHOUT decrypting payloads.

        Returns ``RecoveryProposalSummary`` records — a distinct type
        that carries lifecycle and organizer-safe fields only and
        cannot be mistaken for a complete proposal. Use ``get`` /
        ``get_pending`` when the full plan is required.
        """
        items = query_all(
            self._table,
            KeyConditionExpression=(
                "exchange_id = :exchange_id AND begins_with(proposal_id, :p)"
            ),
            ExpressionAttributeValues={
                ":exchange_id": exchange_id,
                ":p": "r",
            },
            ConsistentRead=True,
        )
        summaries = [
            self._summary_from_item(item) for item in items
        ]
        return tuple(sorted(summaries, key=lambda s: s.attempt))

    # -- writes --------------------------------------------------------------

    def create(
        self, proposal: RecoveryProposal, *, expected_attempt: int
    ) -> None:
        if not isinstance(proposal, RecoveryProposal):
            raise TypeError(
                "proposal must be a RecoveryProposal instance, "
                f"got {type(proposal).__name__}"
            )
        if proposal.status is not RecoveryProposalStatus.PENDING:
            raise ValueError("only PENDING proposals can be created")
        if proposal.attempt != expected_attempt:
            raise ValueError(
                f"proposal attempt {proposal.attempt} does not match "
                f"expected_attempt {expected_attempt}"
            )
        if proposal.proposal_id != proposal_id_for_attempt(proposal.attempt):
            raise ValueError(
                f"proposal_id {proposal.proposal_id!r} does not match "
                f"attempt {proposal.attempt}"
            )
        item = self._item_from_proposal(proposal)
        try:
            self._client.transact_write_items(
                TransactItems=self.create_transact_items(
                    proposal, item=item, expected_attempt=expected_attempt
                )
            )
        except ClientError as exc:
            self._raise_create_error(exc, proposal)

    def create_transact_items(
        self,
        proposal: RecoveryProposal,
        *,
        item: dict[str, Any] | None = None,
        expected_attempt: int,
    ) -> list[dict[str, Any]]:
        """Build the TransactItems for ``create`` without submitting.

        Used by ``DynamoUnitOfWork`` to fold proposal creation into a
        larger transaction. ``item`` may be pre-built (e.g. already
        encrypted) to avoid double KMS work; otherwise it is built here.
        """
        if item is None:
            item = self._item_from_proposal(proposal)
        return [
            {
                "Put": {
                    "TableName": self._table.name,
                    "Item": item,
                    "ConditionExpression": (
                        "attribute_not_exists(exchange_id)"
                    ),
                }
            },
            {
                "Update": {
                    "TableName": self._table.name,
                    "Key": {
                        "exchange_id": proposal.exchange_id,
                        "proposal_id": STATE_KEY,
                    },
                    "UpdateExpression": (
                        "SET pending_proposal_id = :pid, "
                        "next_attempt = :new_attempt, "
                        "entity_type = :entity"
                    ),
                    "ConditionExpression": (
                        "attribute_not_exists(pending_proposal_id) "
                        "AND (attribute_not_exists(next_attempt) "
                        "AND :expected_attempt = :initial_attempt "
                        "OR next_attempt = :expected_attempt)"
                    ),
                    "ExpressionAttributeValues": {
                        ":pid": proposal.proposal_id,
                        ":new_attempt": expected_attempt + 1,
                        ":entity": _STATE_ENTITY,
                        ":expected_attempt": expected_attempt,
                        ":initial_attempt": 1,
                    },
                }
            },
        ]

    def transition_status(
        self,
        exchange_id: str,
        proposal_id: str,
        new_status: RecoveryProposalStatus,
        *,
        expected_status: RecoveryProposalStatus = (
            RecoveryProposalStatus.PENDING
        ),
        clear_pending: bool = True,
        resolved_at: datetime | None = None,
    ) -> RecoveryProposal:
        if not isinstance(new_status, RecoveryProposalStatus):
            raise TypeError(
                f"new_status must be a RecoveryProposalStatus, "
                f"got {type(new_status).__name__}"
            )
        if not isinstance(expected_status, RecoveryProposalStatus):
            raise TypeError(
                f"expected_status must be a RecoveryProposalStatus, "
                f"got {type(expected_status).__name__}"
            )
        resolved = resolved_at if resolved_at is not None else datetime.now(UTC)
        try:
            self._client.transact_write_items(
                TransactItems=self.transition_transact_items(
                    exchange_id,
                    proposal_id,
                    new_status,
                    expected_status=expected_status,
                    clear_pending=clear_pending,
                    resolved_at=resolved,
                )
            )
        except ClientError as exc:
            self._raise_transition_error(exc, exchange_id, proposal_id)
        return self.get(exchange_id, proposal_id)

    def transition_transact_items(
        self,
        exchange_id: str,
        proposal_id: str,
        new_status: RecoveryProposalStatus,
        *,
        expected_status: RecoveryProposalStatus = (
            RecoveryProposalStatus.PENDING
        ),
        clear_pending: bool = True,
        resolved_at: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Build the TransactItems for ``transition_status`` without
        submitting. Used by ``DynamoUnitOfWork``."""
        resolved = resolved_at if resolved_at is not None else datetime.now(UTC)
        transact_items: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": self._table.name,
                    "Key": {
                        "exchange_id": exchange_id,
                        "proposal_id": proposal_id,
                    },
                    "UpdateExpression": (
                        "SET #s = :new_status, resolved_at = :resolved_at"
                    ),
                    "ConditionExpression": "#s = :expected_status",
                    "ExpressionAttributeNames": {"#s": "status"},
                    "ExpressionAttributeValues": {
                        ":new_status": new_status.value,
                        ":expected_status": expected_status.value,
                        ":resolved_at": resolved.isoformat(),
                    },
                }
            }
        ]
        if clear_pending:
            transact_items.append(
                {
                    "Update": {
                        "TableName": self._table.name,
                        "Key": {
                            "exchange_id": exchange_id,
                            "proposal_id": STATE_KEY,
                        },
                        "UpdateExpression": "REMOVE pending_proposal_id",
                        "ConditionExpression": (
                            "pending_proposal_id = :pid"
                        ),
                        "ExpressionAttributeValues": {
                            ":pid": proposal_id,
                        },
                    }
                }
            )
        return transact_items

    # -- serialization ---------------------------------------------------------

    def _get_item(
        self, exchange_id: str, proposal_id: str
    ) -> dict[str, Any] | None:
        response = self._table.get_item(
            Key={"exchange_id": exchange_id, "proposal_id": proposal_id},
            ConsistentRead=True,
        )
        return response.get("Item")

    def _item_from_proposal(self, proposal: RecoveryProposal) -> dict[str, Any]:
        data = proposal.to_dict()
        payload = {field: data.pop(field) for field in _SENSITIVE_FIELDS}
        item = encode(data)
        item["enc"] = self._cipher.encrypt_proposal(
            exchange_id=proposal.exchange_id,
            proposal_id=proposal.proposal_id,
            payload=payload,
        )
        return item

    def _proposal_from_item(
        self, item: dict[str, Any]
    ) -> RecoveryProposal:
        data = decode(dict(item))
        enc = data.pop("enc", None)
        exchange_id = data.get("exchange_id")
        proposal_id = data.get("proposal_id")
        if not isinstance(enc, dict):
            raise ConsistencyError(
                f"proposal {proposal_id!r} has no encrypted payload"
            )
        try:
            payload = self._cipher.decrypt_proposal(
                exchange_id=exchange_id,
                proposal_id=proposal_id,
                meta=enc,
            )
        except DecryptionError as exc:
            raise ConsistencyError(
                f"proposal {proposal_id!r} payload could not be "
                "decrypted"
            ) from exc
        data.update(payload)
        return RecoveryProposal.from_dict(data)

    @staticmethod
    def _summary_from_item(item: dict[str, Any]) -> RecoveryProposalSummary:
        """Build a metadata-only summary — never touches ``enc``."""
        data = decode(dict(item))
        data.pop("enc", None)
        return RecoveryProposalSummary.from_dict(data)

    # -- error mapping ---------------------------------------------------------

    @staticmethod
    def _cancellation_reasons(exc: ClientError) -> list[dict[str, Any]]:
        return exc.response.get("CancellationReasons", [])

    def _raise_create_error(
        self, exc: ClientError, proposal: RecoveryProposal
    ) -> None:
        code = exc.response.get("Error", {}).get("Code")
        if code not in {
            "TransactionCanceledException",
            "ConditionalCheckFailedException",
        }:
            raise exc
        reasons = self._cancellation_reasons(exc)
        # TransactItems order: [Put proposal, Update STATE].
        if reasons and reasons[0].get("Code") == "ConditionalCheckFailed":
            raise DuplicateError(
                f"proposal already exists: {proposal.proposal_id!r} "
                f"in exchange {proposal.exchange_id!r}"
            ) from exc
        raise ConsistencyError(
            f"cannot create proposal {proposal.proposal_id!r} for "
            f"exchange {proposal.exchange_id!r}: a pending proposal "
            "already exists or the attempt is stale"
        ) from exc

    def _raise_transition_error(
        self, exc: ClientError, exchange_id: str, proposal_id: str
    ) -> None:
        code = exc.response.get("Error", {}).get("Code")
        if code not in {
            "TransactionCanceledException",
            "ConditionalCheckFailedException",
        }:
            raise exc
        # Distinguish unknown proposal from a failed condition.
        try:
            current = self.get(exchange_id, proposal_id)
        except NotFoundError:
            raise NotFoundError(
                f"proposal not found: {proposal_id!r} "
                f"in exchange {exchange_id!r}"
            ) from exc
        reasons = self._cancellation_reasons(exc)
        first = reasons[0].get("Code") if reasons else None
        if first == "ConditionalCheckFailed":
            raise ConsistencyError(
                f"proposal {proposal_id!r} is {current.status.value!r}; "
                "expected a different status for this transition"
            ) from exc
        raise ConsistencyError(
            f"pending pointer for exchange {exchange_id!r} does not "
            f"reference {proposal_id!r}"
        ) from exc

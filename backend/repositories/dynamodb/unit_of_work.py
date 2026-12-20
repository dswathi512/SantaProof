"""DynamoDB-backed UnitOfWork.

Buffers supported repository mutations and commits them as ONE
``TransactWriteItems`` call through the resource-associated client
(``table.meta.client``), which transforms plain Python values into
AttributeValue maps — the same convention used by the existing
transactional repositories (proposals.py / identity_links.py).

Supported buffered writes (the set needed by recovery/revision
workflows):

- ``exchanges.add`` / ``exchanges.update``     -> Put (conditional)
- ``participants.add`` / ``update_status``     -> Put / Update
- ``restrictions.add``                         -> Put
- ``gifts.save``                               -> Put
- ``assignments.replace_generation``           -> Put (KMS-encrypted
  single-item generation, size-guarded)
- ``proposals.create`` / ``transition_status`` -> the exact TransactItems
  built by ``DynamoPendingRecoveryRepository`` action builders, so
  proposal/STATE conditional semantics are identical to standalone use.

Reads delegate live to the real repositories. Unsupported mutating
methods (wishlists, users, identity links) raise ``ConsistencyError``
at call time rather than silently bypassing the transaction.

Atomicity: DynamoDB commits the whole TransactWriteItems atomically.
KMS encryption happens while BUILDING actions (before submission),
never inside the transaction. Conditional cancellations are mapped to
``ConsistencyError``; nothing is retried automatically.
"""

from __future__ import annotations

from typing import Any

from botocore.exceptions import ClientError

from models import (
    ParticipantStatus,
)
from repositories.errors import ConsistencyError
from repositories.interfaces import UnitOfWork

from ._serde import encode, item_size_bytes
from .assignments import _MAX_ITEM_BYTES, DynamoAssignmentRepository, _gen_key
from .exchanges import DynamoExchangeRepository
from .gifts import DynamoGiftProgressRepository
from .participants import DynamoParticipantRepository
from .proposals import STATE_KEY, DynamoPendingRecoveryRepository
from .restrictions import DynamoRestrictionRepository, pair_key

_MUTATING = frozenset(
    {
        "add",
        "update",
        "update_status",
        "save",
        "delete",
        "replace_generation",
        "create",
        "transition_status",
        "provision",
    }
)

_TXN_ERROR_CODES = {
    "TransactionCanceledException",
    "TransactionConflictException",
    "ConditionalCheckFailedException",
}


def _target(table_name: str, key: dict[str, Any]) -> tuple:
    return (table_name, tuple(sorted(key.items())))


class _BufferedRepo:
    """Exposes one repository: reads delegate live, mutations buffer."""

    __slots__ = ("_uow", "_attr", "_repo")

    def __init__(self, uow: DynamoUnitOfWork, attr: str, repo: Any) -> None:
        object.__setattr__(self, "_uow", uow)
        object.__setattr__(self, "_attr", attr)
        object.__setattr__(self, "_repo", repo)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._repo, name)
        if name not in _MUTATING:
            return attr
        uow = object.__getattribute__(self, "_uow")
        owner = object.__getattribute__(self, "_attr")

        def _buffer(*args: Any, **kwargs: Any) -> None:
            uow._ops.append((owner, name, args, kwargs))

        return _buffer


class DynamoUnitOfWork(UnitOfWork):
    """Collects supported writes and commits one TransactWriteItems.

    Parameters
    ----------
    tables:
        ``DynamoTables`` — supplies table names AND the shared
        resource-associated client used for the transaction.
    cipher:
        ``EnvelopeCipher`` — used for assignment-generation and
        proposal encryption while building actions (pre-transaction).
    """

    def __init__(self, *, tables: Any, cipher: Any) -> None:
        self._tables = tables
        self._cipher = cipher
        self._client = tables.exchanges.meta.client
        self._proposals_repo = DynamoPendingRecoveryRepository(
            tables.recovery_proposals, cipher
        )
        self._ops: list[tuple[str, str, tuple, dict]] = []
        self.exchanges = _BufferedRepo(
            self, "exchanges", DynamoExchangeRepository(tables.exchanges)
        )
        self.participants = _BufferedRepo(
            self, "participants", DynamoParticipantRepository(tables.participants)
        )
        self.restrictions = _BufferedRepo(
            self, "restrictions", DynamoRestrictionRepository(tables.restrictions)
        )
        self.wishlists = _BufferedRepo(self, "wishlists", _UnsupportedRW("wishlists"))
        self.assignments = _BufferedRepo(
            self, "assignments",
            DynamoAssignmentRepository(tables.assignments, cipher),
        )
        self.gifts = _BufferedRepo(
            self, "gifts", DynamoGiftProgressRepository(tables.gift_progress)
        )
        self.proposals = _BufferedRepo(
            self, "proposals", self._proposals_repo
        )
        self._bumps: list[str] = []
        self._checks: list[tuple[dict[str, Any], tuple]] = []

    def bump_roster_version(self, exchange_id: str) -> None:
        self._bumps.append(exchange_id)

    def condition_check(
        self,
        table_name: str,
        key: dict[str, Any],
        condition_expression: str,
        *,
        expression_attribute_values: dict[str, Any] | None = None,
        expression_attribute_names: dict[str, str] | None = None,
    ) -> None:
        """Queue a ConditionCheck action for one item.

        Used by recovery flows to assert freshness (e.g. participant
        status, proposal PENDING) inside the same transaction as the
        writes it guards. The item's target is registered so duplicate
        actions on it are rejected like any other write."""
        item: dict[str, Any] = {
            "TableName": table_name,
            "Key": key,
            "ConditionExpression": condition_expression,
        }
        if expression_attribute_values:
            item["ExpressionAttributeValues"] = expression_attribute_values
        if expression_attribute_names:
            item["ExpressionAttributeNames"] = expression_attribute_names
        self._checks.append((item, _target(table_name, key)))

    def check_participant_status(
        self,
        exchange_id: str,
        participant_id: str,
        status: ParticipantStatus,
    ) -> None:
        """Queue a ConditionCheck asserting the participant's
        ``participation_status`` — evaluated against pre-transaction
        state inside the same TransactWriteItems as the buffered writes."""
        if not isinstance(status, ParticipantStatus):
            status = ParticipantStatus(status)
        self.condition_check(
            self._tables.participants.name,
            {"exchange_id": exchange_id, "participant_id": participant_id},
            "#s = :status",
            expression_attribute_names={"#s": "participation_status"},
            expression_attribute_values={":status": status.value},
        )

    # -- transaction lifecycle ----------------------------------------------

    def commit(self) -> None:
        ops = self._ops
        bumps = self._bumps
        checks = self._checks
        self._ops = []
        self._bumps = []
        self._checks = []
        if not ops and not bumps and not checks:
            return
        actions: list[dict[str, Any]] = []
        targets: set[tuple] = set()
        exchange_puts: dict[str, dict[str, Any]] = {}
        for owner, method, args, kwargs in ops:
            new_actions, new_targets = self._build(owner, method, args, kwargs)
            for t in new_targets:
                if t in targets:
                    raise ConsistencyError(
                        "transaction would write the same DynamoDB item "
                        f"twice: {t!r}"
                    )
                targets.add(t)
            actions.extend(new_actions)
            if owner == "exchanges" and method == "update":
                # Full-item Put for this exchange — a roster bump for the
                # same exchange folds into this action instead of adding
                # a second action on the same item.
                exchange_puts[args[0].exchange_id] = new_actions[0]["Put"]
        # One roster_version increment per exchange. When the same commit
        # already carries an exchange update Put, the increment is folded
        # into that item's roster_version field — still exactly one
        # action on the exchange item.
        seen_bumps: set[str] = set()
        for exchange_id in bumps:
            if exchange_id in seen_bumps:
                continue
            seen_bumps.add(exchange_id)
            put = exchange_puts.get(exchange_id)
            if put is not None:
                item = put["Item"]
                item["roster_version"] = item.get("roster_version", 0) + 1
                continue
            t = _target(
                self._tables.exchanges.name, {"exchange_id": exchange_id}
            )
            if t in targets:
                raise ConsistencyError(
                    "transaction would write the exchange item twice: "
                    f"{exchange_id!r} (bump_roster_version cannot be "
                    "combined with an exchange add in one commit)"
                )
            targets.add(t)
            actions.append({
                "Update": {
                    "TableName": self._tables.exchanges.name,
                    "Key": {"exchange_id": exchange_id},
                    "UpdateExpression": (
                        "SET roster_version = "
                        "if_not_exists(roster_version, :zero) + :one"
                    ),
                    "ConditionExpression": "attribute_exists(exchange_id)",
                    "ExpressionAttributeValues": {":zero": 0, ":one": 1},
                }
            })
        # ConditionCheck actions share duplicate-item protection with
        # writes — an item may be checked OR written, not both, within
        # one transaction.
        for item, target in checks:
            if target in targets:
                raise ConsistencyError(
                    "transaction would act on the same DynamoDB item "
                    f"twice: {target!r}"
                )
            targets.add(target)
            actions.append({"ConditionCheck": item})
        if len(actions) > 100:
            raise ConsistencyError(
                f"transaction has {len(actions)} actions; DynamoDB limit is 100"
            )
        try:
            self._client.transact_write_items(TransactItems=actions)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in _TXN_ERROR_CODES:
                reasons = exc.response.get("CancellationReasons", [])
                raise ConsistencyError(
                    "DynamoDB transaction cancelled: "
                    + "; ".join(
                        f"{r.get('Code')}:{r.get('Message', '')}"
                        for r in reasons
                    )
                ) from exc
            raise

    def abort(self) -> None:
        self._ops.clear()
        self._bumps.clear()
        self._checks.clear()

    # -- action builders ------------------------------------------------------

    def _build(self, owner: str, method: str, args: tuple, kwargs: dict):
        if owner == "exchanges":
            return self._exchange_action(method, *args, **kwargs)
        if owner == "participants":
            return self._participant_action(method, *args, **kwargs)
        if owner == "restrictions":
            return self._restriction_action(method, *args, **kwargs)
        if owner == "gifts":
            return self._gift_action(method, *args, **kwargs)
        if owner == "assignments":
            return self._assignment_action(method, *args, **kwargs)
        if owner == "proposals":
            return self._proposal_action(method, *args, **kwargs)
        raise ConsistencyError(
            f"unsupported transactional write: {owner}.{method}"
        )

    def _exchange_action(self, method, *args, **kwargs):
        table = self._tables.exchanges
        if method == "add":
            ex = args[0]
            return (
                [{
                    "Put": {
                        "TableName": table.name,
                        "Item": encode(ex.to_dict()),
                        "ConditionExpression": "attribute_not_exists(exchange_id)",
                    }
                }],
                {_target(table.name, {"exchange_id": ex.exchange_id})},
            )
        if method == "update":
            ex = args[0]
            expected = kwargs.get("expected_version")
            expected_roster = kwargs.get("expected_roster_version")
            condition = "attribute_exists(exchange_id)"
            values: dict[str, Any] = {}
            names: dict[str, str] = {}
            put: dict[str, Any] = {
                "TableName": table.name,
                "Item": encode(ex.to_dict()),
                "ConditionExpression": condition,
            }
            if expected is not None:
                put["ConditionExpression"] += " AND #v = :expected_version"
                names["#v"] = "version"
                values[":expected_version"] = expected
            if expected_roster is not None:
                put["ConditionExpression"] += (
                    " AND roster_version = :expected_roster_version"
                )
                values[":expected_roster_version"] = expected_roster
            if names:
                put["ExpressionAttributeNames"] = names
            if values:
                put["ExpressionAttributeValues"] = values
            return ([{"Put": put}], {_target(table.name, {"exchange_id": ex.exchange_id})})
        raise ConsistencyError(f"unsupported exchange op: {method}")

    def _participant_action(self, method, *args, **kwargs):
        table = self._tables.participants
        if method == "add":
            p = args[0]
            return (
                [{
                    "Put": {
                        "TableName": table.name,
                        "Item": encode(p.to_dict()),
                        "ConditionExpression": (
                            "attribute_not_exists(exchange_id) AND "
                            "attribute_not_exists(participant_id)"
                        ),
                    }
                }],
                {_target(table.name, {
                    "exchange_id": p.exchange_id,
                    "participant_id": p.participant_id,
                })},
            )
        if method == "update_status":
            exchange_id, participant_id, status = args[0], args[1], args[2]
            if not isinstance(status, ParticipantStatus):
                status = ParticipantStatus(status)
            return (
                [{
                    "Update": {
                        "TableName": table.name,
                        "Key": {"exchange_id": exchange_id, "participant_id": participant_id},
                        "UpdateExpression": "SET participation_status = :status",
                        "ConditionExpression": (
                            "attribute_exists(exchange_id) AND attribute_exists(participant_id)"
                        ),
                        "ExpressionAttributeValues": {":status": status.value},
                    }
                }],
                {_target(table.name, {
                    "exchange_id": exchange_id,
                    "participant_id": participant_id,
                })},
            )
        raise ConsistencyError(f"unsupported participant op: {method}")

    def _restriction_action(self, method, *args, **kwargs):
        table = self._tables.restrictions
        if method == "add":
            r = args[0]
            item = encode(r.to_dict())
            item["pair_key"] = pair_key(r.giver_id, r.recipient_id)
            return (
                [{
                    "Put": {
                        "TableName": table.name,
                        "Item": item,
                        "ConditionExpression": "attribute_not_exists(pair_key)",
                    }
                }],
                {_target(table.name, {"exchange_id": r.exchange_id, "pair_key": item["pair_key"]})},
            )
        if method == "delete":
            exchange_id, giver_id, recipient_id = args
            return (
                [{
                    "Delete": {
                        "TableName": table.name,
                        "Key": {
                            "exchange_id": exchange_id,
                            "pair_key": pair_key(giver_id, recipient_id),
                        },
                        "ConditionExpression": "attribute_exists(pair_key)",
                    }
                }],
                {_target(table.name, {
                    "exchange_id": exchange_id,
                    "pair_key": pair_key(giver_id, recipient_id),
                })},
            )
        raise ConsistencyError(f"unsupported restriction op: {method}")

    def _gift_action(self, method, *args, **kwargs):
        table = self._tables.gift_progress
        if method == "save":
            g = args[0]
            return (
                [{"Put": {"TableName": table.name, "Item": encode(g.to_dict())}}],
                {_target(table.name, {"exchange_id": g.exchange_id, "giver_id": g.giver_id})},
            )
        raise ConsistencyError(f"unsupported gift op: {method}")

    def _assignment_action(self, method, *args, **kwargs):
        table = self._tables.assignments
        if method != "replace_generation":
            raise ConsistencyError(f"unsupported assignment op: {method}")
        exchange_id, generation, assignments = args[0], args[1], list(args[2])
        if not isinstance(generation, int) or isinstance(generation, bool) or generation < 1:
            raise ValueError(f"generation must be a positive integer, got {generation!r}")
        from repositories.memory.assignments import InMemoryAssignmentRepository
        InMemoryAssignmentRepository._validate(exchange_id, generation, assignments)
        records: dict[str, Any] = {}
        for a in assignments:
            records[a.giver_id] = self._cipher.encrypt_assignment(
                exchange_id=exchange_id,
                generation=generation,
                giver_id=a.giver_id,
                payload=a.to_dict(),
            )
        item = encode({
            "exchange_id": exchange_id,
            "sort_key": _gen_key(generation),
            "generation": generation,
            "count": len(assignments),
            "records": records,
        })
        if item_size_bytes(item) > _MAX_ITEM_BYTES:
            raise ConsistencyError(
                f"generation {generation} for exchange {exchange_id!r} "
                "exceeds the DynamoDB item-size limit"
            )
        return (
            [{"Put": {"TableName": table.name, "Item": item}}],
            {_target(table.name, {"exchange_id": exchange_id, "sort_key": _gen_key(generation)})},
        )

    def _proposal_action(self, method, *args, **kwargs):
        table = self._tables.recovery_proposals
        repo = self._proposals_repo
        if method == "create":
            proposal = args[0]
            expected = kwargs.get("expected_attempt")
            if expected is None and len(args) > 1:
                expected = args[1]
            actions = repo.create_transact_items(
                proposal, expected_attempt=expected
            )
            targets = {
                _target(table.name, {
                    "exchange_id": proposal.exchange_id,
                    "proposal_id": proposal.proposal_id,
                }),
                _target(table.name, {
                    "exchange_id": proposal.exchange_id,
                    "proposal_id": STATE_KEY,
                }),
            }
            return (actions, targets)
        if method == "transition_status":
            exchange_id, proposal_id, new_status = args[0], args[1], args[2]
            kw = dict(kwargs)
            resolved = kw.pop("resolved_at", None)
            actions = repo.transition_transact_items(
                exchange_id, proposal_id, new_status, resolved_at=resolved, **kw
            )
            targets = {
                _target(table.name, {"exchange_id": exchange_id, "proposal_id": proposal_id}),
            }
            if kw.get("clear_pending", True):
                targets.add(_target(table.name, {
                    "exchange_id": exchange_id,
                    "proposal_id": STATE_KEY,
                }))
            return (actions, targets)
        raise ConsistencyError(f"unsupported proposal op: {method}")


# -- read-through delegates for unimplemented stores -------------------------


class _UnsupportedRW:
    """Mutating methods raise; reads raise too — wishlists/users/links are
    outside the transactional surface (provisioning is already atomic)."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, name: str) -> Any:
        raise ConsistencyError(
            f"{self._name}.{name} is not supported inside DynamoUnitOfWork"
        )

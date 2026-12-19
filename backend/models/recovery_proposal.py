"""RecoveryProposal — a durably persisted recovery plan awaiting or past
a lifecycle transition.

This record carries everything needed to reconstruct the private
``RecoveryPlan`` (the full assignment mapping) plus the organizer-safe
``RecoveryResult``. It is a persistence contract, not an
organizer-facing DTO — the mapping must never leave the trusted backend.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .assignment import Assignment
from .common import (
    DomainModel,
    get_field,
    parse_datetime,
    require_bool,
    require_datetime,
    require_enum,
    require_non_negative_int,
    require_positive_int,
    require_text,
)
from .enums import PrivacyRisk, PurchaseDisruption, RecoveryProposalStatus
from .recovery import RecoveryResult


def _deep_tuple(value: Any) -> Any:
    """Recursively convert lists to tuples (JSON round-trip revival)."""
    if isinstance(value, list):
        return tuple(_deep_tuple(v) for v in value)
    if isinstance(value, dict):
        return {k: _deep_tuple(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class RecoveryProposal(DomainModel):
    exchange_id: str
    proposal_id: str
    attempt: int
    status: RecoveryProposalStatus
    dropped_participant_id: str
    base_version: int
    base_generation: int
    roster_signature: tuple
    plan_generation: int
    assignments: tuple[Assignment, ...]
    changed_count: int
    privacy_risk: PrivacyRisk
    purchase_disruption: PurchaseDisruption
    gift_issues: tuple[str, ...]
    privacy_exceptions: tuple[str, ...]
    requires_organizer_approval: bool
    result: RecoveryResult
    created_at: datetime
    resolved_at: datetime | None = None
    roster_version: int | None = None

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.proposal_id, "proposal_id")
        require_positive_int(self.attempt, "attempt")
        object.__setattr__(
            self,
            "status",
            require_enum(RecoveryProposalStatus, self.status, "status"),
        )
        require_text(self.dropped_participant_id, "dropped_participant_id")
        require_positive_int(self.base_version, "base_version")
        require_positive_int(self.base_generation, "base_generation")
        require_positive_int(self.plan_generation, "plan_generation")
        require_non_negative_int(self.changed_count, "changed_count")
        object.__setattr__(
            self,
            "privacy_risk",
            require_enum(PrivacyRisk, self.privacy_risk, "privacy_risk"),
        )
        object.__setattr__(
            self,
            "purchase_disruption",
            require_enum(
                PurchaseDisruption, self.purchase_disruption,
                "purchase_disruption",
            ),
        )
        require_bool(
            self.requires_organizer_approval,
            "requires_organizer_approval",
        )
        require_datetime(self.created_at, "created_at")
        if self.resolved_at is not None:
            require_datetime(self.resolved_at, "resolved_at")
        if self.roster_version is not None:
            require_non_negative_int(self.roster_version, "roster_version")
        if not isinstance(self.assignments, (list, tuple)):
            raise ValueError("assignments must be a sequence of Assignment")
        object.__setattr__(
            self,
            "assignments",
            tuple(
                a if isinstance(a, Assignment) else Assignment.from_dict(a)
                for a in self.assignments
            ),
        )
        if not isinstance(self.result, RecoveryResult):
            object.__setattr__(
                self, "result", RecoveryResult.from_dict(self.result)
            )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecoveryProposal:
        resolved_at = data.get("resolved_at")
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            proposal_id=get_field(data, "proposal_id"),
            attempt=get_field(data, "attempt"),
            status=get_field(data, "status"),
            dropped_participant_id=get_field(data, "dropped_participant_id"),
            base_version=get_field(data, "base_version"),
            base_generation=get_field(data, "base_generation"),
            roster_signature=_deep_tuple(get_field(data, "roster_signature")),
            plan_generation=get_field(data, "plan_generation"),
            assignments=tuple(get_field(data, "assignments")),
            changed_count=get_field(data, "changed_count"),
            privacy_risk=get_field(data, "privacy_risk"),
            purchase_disruption=get_field(data, "purchase_disruption"),
            gift_issues=tuple(get_field(data, "gift_issues")),
            privacy_exceptions=tuple(get_field(data, "privacy_exceptions")),
            requires_organizer_approval=get_field(
                data, "requires_organizer_approval"
            ),
            result=get_field(data, "result"),
            created_at=parse_datetime(get_field(data, "created_at"), "created_at"),
            resolved_at=(
                parse_datetime(resolved_at, "resolved_at")
                if resolved_at is not None
                else None
            ),
            roster_version=data.get("roster_version"),
        )


@dataclass(frozen=True)
class RecoveryProposalSummary(DomainModel):
    """Metadata-only projection of a recovery proposal.

    Returned by history listings, which must not decrypt proposal
    payloads. Contains lifecycle fields and the organizer-safe
    ``RecoveryResult`` only — never the assignment mapping or plan
    internals. Distinct from ``RecoveryProposal`` so callers cannot
    mistake a summary for a complete proposal.
    """

    exchange_id: str
    proposal_id: str
    attempt: int
    status: RecoveryProposalStatus
    dropped_participant_id: str
    base_version: int
    base_generation: int
    result: RecoveryResult
    created_at: datetime
    resolved_at: datetime | None = None
    roster_version: int | None = None

    def __post_init__(self) -> None:
        require_text(self.exchange_id, "exchange_id")
        require_text(self.proposal_id, "proposal_id")
        require_positive_int(self.attempt, "attempt")
        object.__setattr__(
            self,
            "status",
            require_enum(RecoveryProposalStatus, self.status, "status"),
        )
        require_text(self.dropped_participant_id, "dropped_participant_id")
        require_positive_int(self.base_version, "base_version")
        require_positive_int(self.base_generation, "base_generation")
        if self.roster_version is not None:
            require_non_negative_int(self.roster_version, "roster_version")
        if not isinstance(self.result, RecoveryResult):
            object.__setattr__(
                self, "result", RecoveryResult.from_dict(self.result)
            )
        require_datetime(self.created_at, "created_at")
        if self.resolved_at is not None:
            require_datetime(self.resolved_at, "resolved_at")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecoveryProposalSummary:
        resolved_at = data.get("resolved_at")
        return cls(
            exchange_id=get_field(data, "exchange_id"),
            proposal_id=get_field(data, "proposal_id"),
            attempt=get_field(data, "attempt"),
            status=get_field(data, "status"),
            dropped_participant_id=get_field(data, "dropped_participant_id"),
            base_version=get_field(data, "base_version"),
            base_generation=get_field(data, "base_generation"),
            result=get_field(data, "result"),
            created_at=parse_datetime(get_field(data, "created_at"), "created_at"),
            resolved_at=(
                parse_datetime(resolved_at, "resolved_at")
                if resolved_at is not None
                else None
            ),
            roster_version=data.get("roster_version"),
        )

    @classmethod
    def from_proposal(cls, proposal: RecoveryProposal) -> RecoveryProposalSummary:
        """Project a complete proposal down to its summary."""
        return cls(
            exchange_id=proposal.exchange_id,
            proposal_id=proposal.proposal_id,
            attempt=proposal.attempt,
            status=proposal.status,
            dropped_participant_id=proposal.dropped_participant_id,
            base_version=proposal.base_version,
            base_generation=proposal.base_generation,
            result=proposal.result,
            created_at=proposal.created_at,
            resolved_at=proposal.resolved_at,
            roster_version=proposal.roster_version,
        )

"""RecoveryResult — the outcome of a dropout recovery operation.

This is an organizer-facing contract: it reports aggregate outcomes and
risk signals only. It intentionally contains NO assignment mapping.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import (
    DomainModel,
    get_field,
    require_enum,
    require_non_negative_int,
    require_positive_int,
    require_str_list,
)
from .enums import PrivacyRisk, PurchaseDisruption, RecoveryStatus


@dataclass(frozen=True)
class RecoveryResult(DomainModel):
    status: RecoveryStatus
    generation: int
    privacy_risk: PrivacyRisk
    purchase_disruption: PurchaseDisruption
    changed_count: int
    gift_issues: list[str]
    privacy_exceptions: list[str]
    requires_organizer_approval: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "status", require_enum(RecoveryStatus, self.status, "status")
        )
        require_positive_int(self.generation, "generation")
        object.__setattr__(
            self, "privacy_risk", require_enum(PrivacyRisk, self.privacy_risk, "privacy_risk")
        )
        object.__setattr__(
            self,
            "purchase_disruption",
            require_enum(
                PurchaseDisruption, self.purchase_disruption, "purchase_disruption"
            ),
        )
        require_non_negative_int(self.changed_count, "changed_count")
        object.__setattr__(self, "gift_issues", require_str_list(self.gift_issues, "gift_issues"))
        object.__setattr__(
            self,
            "privacy_exceptions",
            require_str_list(self.privacy_exceptions, "privacy_exceptions"),
        )
        if not isinstance(self.requires_organizer_approval, bool):
            raise ValueError("requires_organizer_approval must be a boolean")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecoveryResult:
        return cls(
            status=get_field(data, "status"),
            generation=get_field(data, "generation"),
            privacy_risk=get_field(data, "privacy_risk"),
            purchase_disruption=get_field(data, "purchase_disruption"),
            changed_count=get_field(data, "changed_count"),
            gift_issues=get_field(data, "gift_issues"),
            privacy_exceptions=get_field(data, "privacy_exceptions"),
            requires_organizer_approval=get_field(data, "requires_organizer_approval"),
        )


@dataclass(frozen=True)
class ParticipantRecoveryOutcome(DomainModel):
    """Participant-safe dropout outcome.

    Returned to the participant who dropped out. Carries ONLY the
    lifecycle status and the activated generation number — never
    recovery diagnostics (changed counts, gift issues, privacy risk,
    purchase disruption, proposal internals), which remain
    organizer-only signals on ``RecoveryResult``.
    """

    status: RecoveryStatus
    generation: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "status", require_enum(RecoveryStatus, self.status, "status")
        )
        require_positive_int(self.generation, "generation")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParticipantRecoveryOutcome:
        return cls(
            status=get_field(data, "status"),
            generation=get_field(data, "generation"),
        )

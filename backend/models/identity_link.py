"""IdentityLink — durable mapping from a Cognito ``sub`` to an
internal SantaProof ``user_id``.

This is a persistence record (like ``RecoveryProposal``), not a
domain entity: it exists solely so the auth boundary can resolve an
authenticated external subject to the internal actor identity.

Invariants enforced by the repository:
- ``subject`` is unique — one Cognito identity maps to at most one
  internal user.
- ``user_id`` is unique — one internal user links to at most one
  Cognito subject. Email is never consulted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import DomainModel, get_field, require_text


@dataclass(frozen=True)
class IdentityLink(DomainModel):
    subject: str
    user_id: str

    def __post_init__(self) -> None:
        require_text(self.subject, "subject")
        require_text(self.user_id, "user_id")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IdentityLink:
        return cls(
            subject=get_field(data, "subject"),
            user_id=get_field(data, "user_id"),
        )

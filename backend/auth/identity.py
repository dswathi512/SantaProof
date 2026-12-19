"""Authenticated-identity contracts.

``AuthenticatedIdentity`` is the ONLY representation of "who is
calling" that application code may trust. It is constructed by the
trusted authentication boundary (the API Gateway JWT authorizer /
its Lambda-side claims extraction) AFTER signature, issuer, audience,
expiry and token-use validation. It deliberately carries no raw JWT
and no unrelated claims — services must never parse tokens.

``ActorContext`` is the minimal per-request application context: the
resolved INTERNAL ``user_id``. It intentionally has no ``sub`` field
so the external identity cannot leak into service logic or be
confused with the internal one.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from models.common import require_enum, require_optional_text, require_text


class TokenUse(StrEnum):
    """Which Cognito token type established the identity."""

    ACCESS = "access"
    ID = "id"


@dataclass(frozen=True)
class AuthenticatedIdentity:
    """A verified external identity, established by the auth boundary.

    ``subject`` is the Cognito ``sub`` claim — the stable external
    identity. ``issuer`` and ``token_use`` record what the authorizer
    verified so downstream audit can distinguish token types. Email is
    deliberately absent: it is mutable and must never be an identity
    key.
    """

    subject: str
    issuer: str
    token_use: TokenUse
    client_id: str | None = None

    def __post_init__(self) -> None:
        require_text(self.subject, "subject")
        require_text(self.issuer, "issuer")
        object.__setattr__(
            self, "token_use", require_enum(TokenUse, self.token_use, "token_use")
        )
        object.__setattr__(
            self,
            "client_id",
            require_optional_text(self.client_id, "client_id"),
        )

    @classmethod
    def from_claims(cls, claims: dict[str, Any]) -> AuthenticatedIdentity:
        """Build an identity from already-verified JWT claims.

        Only the fields this contract needs are read; every other
        claim is ignored. Callers must only pass claims that came from
        the trusted authorizer context — never client-supplied data.
        Missing required claims raise ``ValueError``.
        """
        if not isinstance(claims, dict):
            raise ValueError("claims must be a dict of verified JWT claims")
        token_use = claims.get("token_use")
        if token_use is None:
            # Cognito access tokens carry client_id but no token_use;
            # treat a client_id-bearing claim set as an access token.
            token_use = TokenUse.ACCESS if claims.get("client_id") else None
        return cls(
            subject=claims.get("sub"),
            issuer=claims.get("iss"),
            token_use=token_use,
            client_id=claims.get("client_id") or claims.get("aud"),
        )


@dataclass(frozen=True)
class ActorContext:
    """The resolved internal actor for one request.

    Contains ONLY the internal ``user_id`` — never the Cognito
    ``sub``, never request-supplied identifiers. Unauthenticated
    requests have no ``ActorContext`` at all; there is no
    "anonymous actor" value.
    """

    actor_user_id: str

    def __post_init__(self) -> None:
        require_text(self.actor_user_id, "actor_user_id")

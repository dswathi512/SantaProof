"""API Gateway HTTP API (payload v2) authentication boundary.

Division of responsibility:

- **API Gateway JWT authorizer** (deployed infra, later checkpoint):
  verifies the Cognito JWT signature, issuer, audience/client,
  expiry and token use, then injects the verified claims into
  ``requestContext.authorizer.jwt.claims``.
- **This module**: reads ONLY that trusted context, re-checks the
  application-level requirements (``sub`` present, ``token_use`` is
  ``access``, issuer and client match configuration), builds an
  ``AuthenticatedIdentity`` and resolves it to an ``ActorContext``.

It NEVER performs JWT signature verification itself, NEVER reads
identity from the request body/query/path/headers, and NEVER logs or
persists raw tokens. A request with no valid authorizer context is
unauthenticated — there is no actor fallback.
"""

from __future__ import annotations

import os
from typing import Any

from .errors import UnauthenticatedError
from .identity import ActorContext, AuthenticatedIdentity, TokenUse
from .resolver import IdentityResolver

ISSUER_ENV = "COGNITO_ISSUER"
CLIENT_ID_ENV = "COGNITO_CLIENT_ID"


class LambdaRequestAuthenticator:
    """Turns a verified API Gateway v2 event into an ``ActorContext``.

    ``expected_issuer`` is the Cognito user-pool issuer URL;
    ``expected_client_id`` is the app-client ID access tokens must be
    issued for. Both are configuration, not request data.
    """

    def __init__(
        self,
        resolver: IdentityResolver,
        *,
        expected_issuer: str,
        expected_client_id: str,
    ) -> None:
        if not expected_issuer or not expected_client_id:
            raise ValueError(
                "expected_issuer and expected_client_id are required"
            )
        self._resolver = resolver
        self._expected_issuer = expected_issuer
        self._expected_client_id = expected_client_id

    @classmethod
    def from_environment(
        cls, resolver: IdentityResolver
    ) -> LambdaRequestAuthenticator:
        """Build from ``COGNITO_ISSUER`` / ``COGNITO_CLIENT_ID`` env vars."""
        issuer = os.environ.get(ISSUER_ENV)
        client_id = os.environ.get(CLIENT_ID_ENV)
        if not issuer or not client_id:
            raise ValueError(
                f"{ISSUER_ENV} and {CLIENT_ID_ENV} must be set"
            )
        return cls(
            resolver,
            expected_issuer=issuer,
            expected_client_id=client_id,
        )

    def authenticate(self, event: dict[str, Any]) -> ActorContext:
        """Resolve the request's authenticated actor.

        Raises ``UnauthenticatedError`` when the authorizer context or
        claims are missing/malformed or fail validation, and
        ``UnknownIdentityError`` (an ``AuthenticationError``) when the
        verified subject has no linked internal user.
        """
        return self._resolver.resolve(self.authenticate_identity(event))

    def authenticate_identity(
        self, event: dict[str, Any]
    ) -> AuthenticatedIdentity:
        """Validate claims and return the ``AuthenticatedIdentity``
        WITHOUT resolving it to an internal user.

        Used only by the explicit provisioning route — ordinary
        protected routes must use ``authenticate`` so an unlinked
        subject fails closed before reaching services.
        """
        claims = self._verified_claims(event)
        return AuthenticatedIdentity(
            subject=claims["sub"],
            issuer=claims["iss"],
            token_use=TokenUse.ACCESS,
            client_id=self._client_id(claims),
        )

    # -- claim extraction ---------------------------------------------------

    def _verified_claims(self, event: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(event, dict):
            raise UnauthenticatedError("malformed API Gateway event")
        request_context = event.get("requestContext")
        if not isinstance(request_context, dict):
            raise UnauthenticatedError("missing request context")
        authorizer = request_context.get("authorizer")
        if not isinstance(authorizer, dict):
            raise UnauthenticatedError("missing authorizer context")
        jwt = authorizer.get("jwt")
        if not isinstance(jwt, dict):
            raise UnauthenticatedError("missing JWT authorizer context")
        claims = jwt.get("claims")
        if not isinstance(claims, dict):
            raise UnauthenticatedError("missing verified JWT claims")
        self._validate_claims(claims)
        return claims

    def _validate_claims(self, claims: dict[str, Any]) -> None:
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise UnauthenticatedError("verified claims missing 'sub'")
        if claims.get("token_use") != TokenUse.ACCESS.value:
            raise UnauthenticatedError(
                "only access tokens are accepted"
            )
        if claims.get("iss") != self._expected_issuer:
            raise UnauthenticatedError("unexpected token issuer")
        if self._client_id(claims) != self._expected_client_id:
            raise UnauthenticatedError("unexpected token client")

    @staticmethod
    def _client_id(claims: dict[str, Any]) -> Any:
        # Access tokens carry ``client_id``; ``aud`` is the fallback
        # ONLY when ``client_id`` is absent — a present-but-empty or
        # mismatched ``client_id`` must never be bypassed by a
        # matching ``aud``.
        client_id = claims.get("client_id")
        if client_id is not None:
            return client_id
        return claims.get("aud")

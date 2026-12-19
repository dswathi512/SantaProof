"""SantaProof authentication boundary.

Contracts for the trusted authentication layer (API Gateway Cognito
JWT authorizer) and the resolution of an authenticated external
identity (Cognito ``sub``) to SantaProof's internal ``user_id``.

Nothing in this package verifies JWTs or talks to Cognito — that is
the authorizer's job. Code here only consumes an already-verified
identity and never sees raw tokens.
"""

from .boundary import LambdaRequestAuthenticator
from .errors import (
    AuthenticationError,
    UnauthenticatedError,
    UnknownIdentityError,
)
from .identity import ActorContext, AuthenticatedIdentity, TokenUse
from .resolver import IdentityResolver

__all__ = [
    "ActorContext",
    "AuthenticatedIdentity",
    "AuthenticationError",
    "IdentityResolver",
    "LambdaRequestAuthenticator",
    "TokenUse",
    "UnauthenticatedError",
    "UnknownIdentityError",
]

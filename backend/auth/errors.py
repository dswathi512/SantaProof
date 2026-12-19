"""Authentication-layer errors.

Distinct from ``services.errors.UnauthorizedError`` (authorization:
authenticated actor may not touch this resource) and from repository
errors. Authentication failures must be distinguishable internally
without leaking account details externally.
"""


class AuthenticationError(Exception):
    """Base class for authentication-boundary failures."""


class UnauthenticatedError(AuthenticationError):
    """The request carries no usable verified identity.

    Raised for missing/malformed authorizer context and for claims
    that fail boundary validation (missing ``sub``, non-access
    ``token_use``, unexpected issuer or client). Deliberately carries
    no detail about *why* beyond the exception message — callers must
    not leak claim contents to clients.
    """


class UnknownIdentityError(AuthenticationError):
    """The authenticated subject has no linked internal user.

    Raised instead of auto-provisioning: there is no self-service
    registration lifecycle yet, so an authenticated-but-unlinked
    subject fails closed. Never reveals whether an email or account
    exists — the only input is the verified ``sub`` claim.
    """

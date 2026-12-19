"""IdentityResolver — Cognito ``sub`` -> internal ``user_id``.

The single bridge between the authenticated external identity and
SantaProof's internal user IDs. Application services receive only the
resolved ``ActorContext.actor_user_id``; they never see the ``sub``.

Resolution rules (deliberately fail-closed):
- A subject with no ``IdentityLink`` raises ``UnknownIdentityError``.
  There is NO auto-provisioning and NO email-based linking: SantaProof
  has no self-service registration lifecycle yet, and matching on
  email would let a mutable, unverified attribute attach an external
  identity to the wrong account.
- A link pointing at a missing user also raises ``UnknownIdentityError``
  (stale links fail closed rather than resurrecting actors).
- Resolution is read-only and idempotent — repeated calls return the
  same actor and never create users or links.
"""

from __future__ import annotations

from models import User
from repositories import (
    IdentityLinkRepository,
    NotFoundError,
    UserRepository,
)

from .errors import UnknownIdentityError
from .identity import ActorContext, AuthenticatedIdentity


class IdentityResolver:
    def __init__(
        self,
        *,
        users: UserRepository,
        identity_links: IdentityLinkRepository,
    ) -> None:
        self._users = users
        self._links = identity_links

    def resolve(self, identity: AuthenticatedIdentity) -> ActorContext:
        """Resolve a verified identity to the internal actor context.

        Raises ``TypeError`` for non-identity input, ``ValueError`` is
        impossible for a constructed ``AuthenticatedIdentity`` (its
        fields are validated at construction), and
        ``UnknownIdentityError`` when no link exists or the linked user
        is gone.
        """
        if not isinstance(identity, AuthenticatedIdentity):
            raise TypeError(
                f"identity must be an AuthenticatedIdentity, "
                f"got {type(identity).__name__}"
            )
        try:
            link = self._links.get_by_subject(identity.subject)
        except NotFoundError:
            raise UnknownIdentityError(
                "authenticated subject is not linked to an internal user"
            ) from None
        try:
            user = self._users.get(link.user_id)
        except NotFoundError:
            raise UnknownIdentityError(
                "identity link references a missing internal user"
            ) from None
        if not isinstance(user, User):
            raise TypeError(
                f"users repository returned {type(user).__name__}, "
                "expected User"
            )
        return ActorContext(actor_user_id=user.user_id)

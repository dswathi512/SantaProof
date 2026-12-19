"""User provisioning service.

Explicit registration path — SEPARATE from ``IdentityResolver``,
which stays read-only. Provisioning is the only operation that may
create an internal ``User`` together with its ``IdentityLink``, and
it delegates the atomic write to ``IdentityLinkRepository.provision``
so a user can never be orphaned from its link (or vice versa).

Identity comes ONLY from the trusted ``AuthenticatedIdentity`` —
never from request bodies, query params, path params or headers.
Email/display name are profile data supplied by the caller, not
identity, and are only used when a NEW user is created; re-provisioning
an already-linked subject returns the existing actor unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from auth import ActorContext, AuthenticatedIdentity, TokenUse
from auth.errors import AuthenticationError
from models import IdentityLink, User
from repositories import (
    ConsistencyError,
    DuplicateError,
    IdentityLinkRepository,
    NotFoundError,
    UserRepository,
)

from .errors import ConcurrentModificationError, UserNotFoundError


class UserService:
    def __init__(
        self,
        *,
        users: UserRepository,
        identity_links: IdentityLinkRepository,
    ) -> None:
        self._users = users
        self._links = identity_links

    def provision(
        self,
        identity: AuthenticatedIdentity,
        *,
        email: str,
        display_name: str,
    ) -> ActorContext:
        """Provision (or resolve) the internal user for a verified
        access-token identity and return its ``ActorContext``.

        Idempotent: an already-linked subject returns the existing
        actor without creating duplicates — safe for client retries
        and concurrent provisioning races (the atomic repository write
        picks one winner; losers resolve the winner's link).
        """
        if not isinstance(identity, AuthenticatedIdentity):
            raise TypeError(
                f"identity must be an AuthenticatedIdentity, "
                f"got {type(identity).__name__}"
            )
        if identity.token_use is not TokenUse.ACCESS:
            raise AuthenticationError(
                "user provisioning requires an access-token identity"
            )

        existing = self._link_for(identity.subject)
        if existing is not None:
            return ActorContext(actor_user_id=self._user_id_for(existing))

        user = User(
            user_id=f"usr-{uuid.uuid4().hex[:12]}",
            email=email,
            display_name=display_name,
            created_at=datetime.now(UTC),
            # Caller-supplied email is profile data, never verified —
            # only a trusted verification flow may set this later.
            email_verified=False,
        )
        link = IdentityLink(subject=identity.subject, user_id=user.user_id)
        try:
            self._links.provision(user, link)
        except (ConsistencyError, DuplicateError):
            # Lost a concurrent provisioning race — resolve whichever
            # link won; if none exists the failure is genuine.
            winner = self._link_for(identity.subject)
            if winner is None:
                raise ConcurrentModificationError(
                    f"identity provisioning for subject "
                    f"{identity.subject!r} conflicted"
                ) from None
            return ActorContext(actor_user_id=self._user_id_for(winner))
        return ActorContext(actor_user_id=user.user_id)

    def get_profile(self, actor_user_id: str) -> User:
        """Return the actor's own user profile. Read-only; the actor
        id comes exclusively from the resolved ``ActorContext``."""
        try:
            return self._users.get(actor_user_id)
        except NotFoundError:
            raise UserNotFoundError(
                f"user not found: {actor_user_id!r}"
            ) from None

    # -- internals ---------------------------------------------------------

    def _link_for(self, subject: str) -> IdentityLink | None:
        try:
            return self._links.get_by_subject(subject)
        except NotFoundError:
            return None

    def _user_id_for(self, link: IdentityLink) -> str:
        try:
            return self._users.get(link.user_id).user_id
        except NotFoundError:
            raise UserNotFoundError(
                f"identity link references missing user {link.user_id!r}"
            ) from None

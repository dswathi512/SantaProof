"""In-memory IdentityLinkRepository.

Mirrors the intended durable semantics — one subject per link, one
link per user, atomic user+link provisioning — without AWS. Used by
tests and local development.

``provision`` delegates the user write to the injected
``UserRepository`` while holding this repository's lock, which
approximates the DynamoDB adapter's single-transaction atomicity for
single-process use.
"""

from __future__ import annotations

import threading

from models import IdentityLink, User
from repositories.errors import ConsistencyError, DuplicateError, NotFoundError
from repositories.interfaces import IdentityLinkRepository, UserRepository


class InMemoryIdentityLinkRepository(IdentityLinkRepository):
    def __init__(self, users: UserRepository) -> None:
        self._users = users
        self._by_subject: dict[str, IdentityLink] = {}
        self._by_user: dict[str, str] = {}  # user_id -> subject
        self._lock = threading.RLock()

    def add(self, link: IdentityLink) -> None:
        if not isinstance(link, IdentityLink):
            raise TypeError(
                f"link must be an IdentityLink instance, got {type(link).__name__}"
            )
        with self._lock:
            self._check_link_conflicts(link)
            self._store(link)

    def get_by_subject(self, subject: str) -> IdentityLink:
        with self._lock:
            try:
                return self._by_subject[subject]
            except KeyError:
                raise NotFoundError(f"no identity link for subject {subject!r}") from None

    def get_for_user(self, user_id: str) -> IdentityLink:
        with self._lock:
            subject = self._by_user.get(user_id)
            if subject is None:
                raise NotFoundError(f"no identity link for user {user_id!r}")
            return self._by_subject[subject]

    def provision(self, user: User, link: IdentityLink) -> None:
        if not isinstance(user, User):
            raise TypeError(
                f"user must be a User instance, got {type(user).__name__}"
            )
        if not isinstance(link, IdentityLink):
            raise TypeError(
                f"link must be an IdentityLink instance, got {type(link).__name__}"
            )
        if link.user_id != user.user_id:
            raise ValueError("link.user_id must match user.user_id")
        with self._lock:
            sub_link = self._by_subject.get(link.subject)
            user_link = self._by_user.get(link.user_id)
            user_exists = self._users.exists(user.user_id)
            if sub_link is not None or user_link is not None or user_exists:
                # Idempotent only when user + both link directions are
                # already consistent; anything else is a conflict.
                if (
                    sub_link == link
                    and user_link == link.subject
                    and user_exists
                ):
                    return
                raise ConsistencyError(
                    f"cannot provision identity for subject "
                    f"{link.subject!r}: conflicting existing state"
                )
            self._users.add(user)
            self._store(link)

    # -- internals ---------------------------------------------------------

    def _check_link_conflicts(self, link: IdentityLink) -> None:
        if link.subject in self._by_subject:
            raise DuplicateError(f"identity link already exists: {link.subject!r}")
        existing_subject = self._by_user.get(link.user_id)
        if existing_subject is not None and existing_subject != link.subject:
            raise ConsistencyError(
                f"user {link.user_id!r} is already linked to a different "
                f"Cognito subject"
            )

    def _store(self, link: IdentityLink) -> None:
        self._by_subject[link.subject] = link
        self._by_user[link.user_id] = link.subject

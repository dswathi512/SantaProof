"""In-memory UserRepository."""

from __future__ import annotations

import threading

from models import User
from repositories.errors import DuplicateError, NotFoundError
from repositories.interfaces import UserRepository


class InMemoryUserRepository(UserRepository):
    def __init__(self) -> None:
        self._users: dict[str, User] = {}
        self._lock = threading.RLock()

    def add(self, user: User) -> None:
        if not isinstance(user, User):
            raise TypeError(f"user must be a User instance, got {type(user).__name__}")
        with self._lock:
            if user.user_id in self._users:
                raise DuplicateError(f"user already exists: {user.user_id!r}")
            self._users[user.user_id] = user

    def get(self, user_id: str) -> User:
        with self._lock:
            try:
                return self._users[user_id]
            except KeyError:
                raise NotFoundError(f"user not found: {user_id!r}") from None

    def exists(self, user_id: str) -> bool:
        with self._lock:
            return user_id in self._users

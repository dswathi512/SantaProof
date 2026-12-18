"""Repository-layer errors.

Predictable, storage-agnostic errors raised by repository interfaces and
their implementations. Services translate these into API-level errors.
"""


class RepositoryError(Exception):
    """Base class for all repository errors."""


class NotFoundError(RepositoryError):
    """Raised when a requested entity does not exist."""


class DuplicateError(RepositoryError):
    """Raised when adding an entity whose identity already exists."""


class ConsistencyError(RepositoryError):
    """Raised when an operation would violate storage invariants
    (e.g. a partial or non-bijective assignment generation)."""

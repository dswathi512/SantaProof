"""Collection-level validation across domain models.

Per-model invariants live in each model's ``__post_init__``. This module
covers rules that span multiple model instances.
"""

from __future__ import annotations

from collections.abc import Iterable

from .restriction import Restriction


def validate_unique_restrictions(restrictions: Iterable[Restriction]) -> None:
    """Reject duplicate restrictions.

    A duplicate is the same ``(exchange_id, giver_id, recipient_id)`` triple.
    Restrictions are directed: ``A -> B`` and ``B -> A`` are distinct and both
    allowed.
    """
    seen: set[tuple[str, str, str]] = set()
    for restriction in restrictions:
        key = (
            restriction.exchange_id,
            restriction.giver_id,
            restriction.recipient_id,
        )
        if key in seen:
            raise ValueError(
                "duplicate restriction: "
                f"{restriction.giver_id!r} -> {restriction.recipient_id!r} "
                f"in exchange {restriction.exchange_id!r}"
            )
        seen.add(key)

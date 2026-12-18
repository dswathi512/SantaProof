"""Randomized bipartite perfect matching via augmenting paths.

Uses Kuhn's algorithm (depth-first augmenting paths). Giver processing
order and each adjacency list are shuffled with a seeded ``random.Random``
so results are reproducible in tests. This does NOT produce a uniform
distribution over all valid matchings — it produces *a* valid perfect
matching when one exists.

If the algorithm cannot match every giver, no perfect matching exists
(augmenting-path algorithms find a maximum matching), and ``None`` is
returned. Callers must never publish partial results.
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping


def find_perfect_matching(
    adjacency: Mapping[str, Iterable[str]],
    seed: int | None = None,
) -> dict[str, str] | None:
    """Find a perfect matching in a bipartite graph.

    Args:
        adjacency: mapping of giver ID -> iterable of eligible recipient IDs.
            Every giver and every potential recipient must appear as keys or
            values consistently; the caller is responsible for building a
            square graph (same giver and recipient sets).
        seed: optional seed for reproducible traversal order.

    Returns:
        ``{giver_id: recipient_id}`` covering every giver exactly once, or
        ``None`` if no perfect matching exists.
    """
    givers = list(adjacency.keys())
    if not givers:
        return {}

    rng = random.Random(seed)
    giver_order = list(givers)
    rng.shuffle(giver_order)
    shuffled_adjacency = {
        giver: _shuffled(list(adjacency[giver]), rng) for giver in givers
    }

    recipient_to_giver: dict[str, str] = {}

    def augment(giver: str, seen: set[str]) -> bool:
        for recipient in shuffled_adjacency[giver]:
            if recipient in seen:
                continue
            seen.add(recipient)
            current = recipient_to_giver.get(recipient)
            if current is None or augment(current, seen):
                recipient_to_giver[recipient] = giver
                return True
        return False

    for giver in giver_order:
        if not augment(giver, set()):
            return None

    if len(recipient_to_giver) != len(givers):
        return None
    return {giver: recipient for recipient, giver in recipient_to_giver.items()}


def _shuffled(items: list[str], rng: random.Random) -> list[str]:
    result = list(items)
    rng.shuffle(result)
    return result

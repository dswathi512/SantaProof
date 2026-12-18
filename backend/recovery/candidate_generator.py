"""Bounded exact candidate generation for dropout recovery.

Uses depth-first backtracking with MRV (minimum remaining values) variable
ordering and forward pruning. Giver tie-breaks and recipient order are
shuffled with a seeded RNG so candidate order is randomized but
reproducible — it does not systematically privilege any participant.

Bounds are explicit: ``max_candidates`` and ``max_search_nodes``. The
result distinguishes three outcomes that must never be conflated:

- ``proven_infeasible``: the search space was fully explored (``exhausted``)
  and no complete matching exists.
- ``truncated``: the search stopped early due to a limit. A truncated
  search with zero candidates has NOT proven infeasibility.
- candidates found: a bounded, possibly non-exhaustive pool.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from matching.constraints import build_adjacency

from .context_builder import RecoveryContext

# A candidate mapping is a sorted tuple of (giver_id, recipient_id) pairs —
# immutable and hashable for deduplication.
CandidateMapping = tuple[tuple[str, str], ...]

DEFAULT_MAX_CANDIDATES = 100
DEFAULT_MAX_SEARCH_NODES = 50_000


@dataclass(frozen=True)
class CandidateSearchResult:
    candidates: tuple[CandidateMapping, ...]
    nodes_visited: int
    exhausted: bool
    truncated: bool

    @property
    def proven_infeasible(self) -> bool:
        """True only when the entire search space was explored with no result."""
        return self.exhausted and not self.candidates


def generate_candidates(
    context: RecoveryContext,
    *,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    max_search_nodes: int = DEFAULT_MAX_SEARCH_NODES,
    seed: int | None = None,
) -> CandidateSearchResult:
    """Generate up to ``max_candidates`` distinct complete matchings.

    The remaining participant set must have at least two members; smaller
    sets are trivially proven infeasible (a participant cannot gift
    themselves).
    """
    if max_candidates < 1:
        raise ValueError("max_candidates must be >= 1")
    if max_search_nodes < 1:
        raise ValueError("max_search_nodes must be >= 1")

    giver_ids = list(context.remaining_participant_ids)
    if len(giver_ids) < 2:
        return CandidateSearchResult((), 0, exhausted=True, truncated=False)

    adjacency = build_adjacency(giver_ids, context.restrictions)
    rng = random.Random(seed)

    # Randomized priority order for MRV tie-breaks; recipient lists shuffled
    # once so each branch order is randomized but stable within the search.
    priority = list(giver_ids)
    rng.shuffle(priority)
    shuffled_adjacency = {
        giver: _shuffled(list(adjacency[giver]), rng) for giver in giver_ids
    }

    assigned: dict[str, str] = {}
    used_recipients: set[str] = set()
    candidates: list[CandidateMapping] = []
    seen: set[CandidateMapping] = set()
    nodes = 0
    stopped_early = False

    def search() -> None:
        nonlocal nodes, stopped_early
        if stopped_early:
            return
        nodes += 1
        if nodes > max_search_nodes:
            stopped_early = True
            return
        if len(assigned) == len(giver_ids):
            mapping = tuple(sorted(assigned.items()))
            if mapping not in seen:
                seen.add(mapping)
                candidates.append(mapping)
            return

        # MRV: unassigned giver with fewest currently-eligible recipients.
        # Ties broken by randomized priority order.
        best_giver: str | None = None
        best_options: list[str] | None = None
        for giver in priority:
            if giver in assigned:
                continue
            options = [
                r for r in shuffled_adjacency[giver] if r not in used_recipients
            ]
            if best_options is None or len(options) < len(best_options):
                best_giver, best_options = giver, options
        if not best_options:
            return  # dead end — prune

        for recipient in best_options:
            # Reaching the candidate limit only truncates the search when
            # unexplored options actually remain; if this was the final
            # branch of the final node, the space is still exhausted.
            if len(candidates) >= max_candidates:
                stopped_early = True
                return
            assigned[best_giver] = recipient  # type: ignore[index]
            used_recipients.add(recipient)
            search()
            del assigned[best_giver]
            used_recipients.discard(recipient)
            if stopped_early:
                return

    search()
    return CandidateSearchResult(
        candidates=tuple(candidates),
        nodes_visited=nodes,
        exhausted=not stopped_early,
        truncated=stopped_early,
    )


def _shuffled(items: list[str], rng: random.Random) -> list[str]:
    result = list(items)
    rng.shuffle(result)
    return result

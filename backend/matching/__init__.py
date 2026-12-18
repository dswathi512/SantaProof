"""SantaProof matching engine.

Pure Python — no AWS, no persistence, no business logic beyond graph
matching and constraint validation.
"""

from .constraints import (
    active_participant_ids,
    build_adjacency,
    validate_restrictions,
)
from .errors import InfeasibleMatchingError, InvalidMatchingError, MatchingError
from .initial_draw import INITIAL_GENERATION, initial_draw
from .matching_solver import find_perfect_matching
from .validate import validate_matching

__all__ = [
    "INITIAL_GENERATION",
    "InfeasibleMatchingError",
    "InvalidMatchingError",
    "MatchingError",
    "active_participant_ids",
    "build_adjacency",
    "find_perfect_matching",
    "initial_draw",
    "validate_matching",
    "validate_restrictions",
]

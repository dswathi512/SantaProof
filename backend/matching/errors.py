"""Matching engine exceptions."""


class MatchingError(Exception):
    """Base class for matching engine errors."""


class InfeasibleMatchingError(MatchingError):
    """No perfect matching exists for the given participants and constraints.

    Raised instead of ever returning partial assignments.
    """


class InvalidMatchingError(MatchingError):
    """A produced matching failed independent validation."""

import pytest

from .helpers import build_env


@pytest.fixture
def env():
    """Fresh repositories and all five services per test."""
    return build_env()

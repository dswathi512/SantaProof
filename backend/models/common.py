"""Shared validation and serialization helpers for domain models.

Domain models are frozen dataclasses. Validation happens in
``__post_init__``; serialization is JSON-compatible via ``to_dict`` /
``from_dict`` with ISO 8601 dates and timestamps.
"""

from __future__ import annotations

import math
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any


class DomainModel:
    """Base class providing JSON-compatible ``to_dict`` serialization."""

    def to_dict(self) -> dict[str, Any]:
        return {f.name: _serialize(getattr(self, f.name)) for f in fields(self)}  # type: ignore[attr-defined]


def _serialize(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return value.to_dict()  # type: ignore[attr-defined]
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    return value


def require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def require_optional_text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    return require_text(value, field)


def require_enum[E: Enum](enum_cls: type[E], value: Any, field: str) -> E:
    if isinstance(value, enum_cls):
        return value
    try:
        return enum_cls(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a valid {enum_cls.__name__}, got {value!r}") from exc


def require_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise ValueError(f"{field} must be a datetime, got {value!r}")
    return value


def require_date(value: Any, field: str) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError(f"{field} must be a date, got {value!r}")
    return value


def require_amount(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number, got {value!r}")
    amount = float(value)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError(f"{field} must be a positive finite number, got {value!r}")
    return amount


def require_optional_amount(value: Any, field: str) -> float | None:
    if value is None:
        return None
    return require_amount(value, field)


def require_positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer, got {value!r}")
    return value


def require_non_negative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer, got {value!r}")
    return value


def require_currency(value: Any, field: str = "currency") -> str:
    if not isinstance(value, str) or len(value) != 3 or not value.isalpha():
        raise ValueError(f"{field} must be a 3-letter currency code, got {value!r}")
    return value.upper()


def require_bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean, got {value!r}")
    return value


def require_str_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{field} must be a list of strings")
    return list(value)


def require_optional_str_list(value: Any, field: str) -> list[str] | None:
    if value is None:
        return None
    return require_str_list(value, field)


def parse_datetime(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO 8601 datetime, got {value!r}") from exc
    raise ValueError(f"{field} must be an ISO 8601 datetime, got {value!r}")


def parse_date(value: Any, field: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO 8601 date, got {value!r}") from exc
    raise ValueError(f"{field} must be an ISO 8601 date, got {value!r}")


def get_field(data: dict[str, Any], key: str) -> Any:
    if not isinstance(data, dict) or key not in data:
        raise ValueError(f"missing required field '{key}'")
    return data[key]

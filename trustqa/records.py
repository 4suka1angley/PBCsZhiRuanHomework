"""Read one UTF-8 JSON object per line, retaining the location of bad records."""

import json
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


def require_text(value: object, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} 需要非空字符串")


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"重复的 JSON 字段 {key}")
        obj[key] = value
    return obj


def _invalid_number(token: str) -> None:
    raise ValueError(f"{token} 不是合法 JSON 数字，未知数值请用 null")


def load_records(path: Path, factory: Callable[..., T]) -> list[T]:
    records = []
    with path.open("rb") as lines:
        for line_no, raw in enumerate(lines, start=1):
            try:
                line = raw.decode("utf-8-sig" if line_no == 1 else "utf-8")
                if not line.strip():
                    raise ValueError("JSONL 不允许空行")
                # Do not round a probability across 0, 1, or a bin edge at load time.
                fields = json.loads(
                    line,
                    object_pairs_hook=unique_keys,
                    parse_constant=_invalid_number,
                    parse_float=Decimal,
                )
                if not isinstance(fields, dict):
                    raise ValueError("每行应为一个 JSON 对象")
                records.append(factory(**fields))
            except (TypeError, ValueError, InvalidOperation, RecursionError) as exc:
                raise ValueError(f"{path}:{line_no} {exc}") from exc
    return records

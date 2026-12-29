"""Deterministic UTF-8 artifacts for offline runs."""

import hashlib
import json
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile


def encode(value: object) -> str:
    """Serialize Decimal probabilities without rounding across a calibration boundary."""
    if isinstance(value, dict):
        return "{" + ",".join(encode(k) + ":" + encode(v) for k, v in value.items()) + "}"
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(map(encode, value)) + "]"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("不能写入非有限数值")
        return str(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def lines(rows: Iterable[dict]) -> str:
    return "".join(encode(row) + "\n" for row in rows)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save(path: Path, text: str) -> None:
    """Replace a single derived artifact only after the complete contents are written."""
    if path.is_symlink():
        raise ValueError(f"不能覆盖符号链接 {path}")
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text.encode("utf-8"))
        except Exception:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

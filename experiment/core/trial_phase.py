from __future__ import annotations

from typing import Any, Mapping


def is_warmup_row(row: Mapping[str, Any]) -> bool:
    """Recognize practice flags in runtime rows and CSV exports."""
    return (
        str(row.get("phase", "")).strip().lower() == "warmup"
        or str(row.get("is_warmup", "")).strip().lower() in {"1", "1.0", "true", "yes"}
    )

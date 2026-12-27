from __future__ import annotations

import sys
import json
from pathlib import Path
from typing import Any, Dict, Optional


def bundled_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


def runtime_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_resource_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return bundled_root() / p


def resolve_runtime_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return runtime_root() / p


def ensure_dir(path: str | Path) -> Path:
    p = resolve_runtime_path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path: str | Path) -> Dict[str, Any]:
    with open(resolve_resource_path(path), "r", encoding="utf-8") as f:
        return json.load(f)


def assert_file_exists(path: str | Path, label: Optional[str] = None) -> None:
    p = resolve_resource_path(path)
    if not p.exists():
        raise FileNotFoundError(f"Missing file{f' ({label})' if label else ''}: {p.as_posix()}")

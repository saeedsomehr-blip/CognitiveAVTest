"""Final-protocol settings and portable YAML persistence."""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict
import yaml
from .final_settings import show_final_protocol_settings


def show_settings_dialog(cfg: Dict[str, Any]) -> Dict[str, Any] | None:
    return show_final_protocol_settings(deepcopy(cfg))


def save_user_settings(cfg: Dict[str, Any], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    saved_cfg = deepcopy(cfg)

    # load_config resolves project paths for runtime use. Convert paths located
    # inside this project back to relative paths before persisting settings so
    # config_user.yaml remains portable between computers.
    project_root = p.resolve().parent.parent
    saved_paths = saved_cfg.get("paths", {})
    for key in (
        "data_raw_dir",
        "data_summary_dir",
        "data_events_dir",
        "fixed_audio_bank_dir",
    ):
        value = saved_paths.get(key)
        if value is None or str(value).strip() == "":
            continue
        candidate = Path(value)
        if not candidate.is_absolute():
            saved_paths[key] = candidate.as_posix()
            continue
        try:
            saved_paths[key] = candidate.resolve().relative_to(project_root).as_posix()
        except ValueError:
            # Preserve intentional external paths outside the project.
            saved_paths[key] = str(candidate)

    for key in list(saved_cfg):
        if key.startswith("_runtime_"):
            del saved_cfg[key]

    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(saved_cfg, f, allow_unicode=True, sort_keys=False)

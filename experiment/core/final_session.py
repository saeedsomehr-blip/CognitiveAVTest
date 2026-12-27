"""Full session metadata stored beside raw CSVs, independent of the summary."""

from __future__ import annotations

import json
from pathlib import Path


def write_final_session_metadata(*, path, cfg, context, info_rows, motor_states, artifacts):
    # These sections drive final_v2. Legacy adaptive, staircase and distractor
    # configuration is deliberately excluded from the current-protocol archive.
    settings = {key: cfg[key] for key in ("app", "protocol", "stimuli", "keys", "display", "audio", "eeg")
                if key in cfg}
    settings["final_protocol"] = {key: value for key, value in cfg["final_protocol"].items()
                                   if key != "transition_quota_each"}
    settings["audio_bank_dir"] = cfg.get("paths", {}).get("fixed_audio_bank_dir", "")
    metadata = {
        "export_schema_version": 2,
        "session": context,
        "run": {row["field"]: row.get("value", "") for row in info_rows
                if not row["field"].startswith("final.")},
        "settings": settings,
        "motor_calibration": motor_states,
        "artifacts": {key: str(value) if value is not None else "" for key, value in artifacts.items()},
    }
    dst = Path(path)
    dst.write_text(json.dumps(metadata, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return dst

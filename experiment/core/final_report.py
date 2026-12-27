"""Essential results for the current final protocol, derived from saved trials.

Detailed observations and timing diagnostics belong in the raw CSV/event files.
Percentages here use a 0-100 scale; RTs include correct, valid responses only.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any

from .final_metrics import compute_final_metrics, number, summarize_trials, valid_rt_ms
from .trial_phase import is_warmup_row
from .types import FINAL_BLOCKS, MOTOR_BLOCKS


RESULT_HEADERS = [
    "trials", "correct_trials", "accuracy_pct", "correct_response_rt_n",
    "mean_correct_rt_ms", "median_correct_rt_ms", "sd_correct_rt_ms",
]
ACCURACY_HEADERS = [
    "target_correct_trials", "target_accuracy_pct", "nontarget_trials",
    "nontarget_correct_trials", "nontarget_accuracy_pct", "correct_rt_excluded_n",
]


def _one(value: Any) -> bool:
    return str(value).strip() == "1"


def _results(result: dict) -> list[Any]:
    return [result["trials"], result["correct_trials"], _rounded(result["accuracy_pct"], 2),
            result["correct_rt_n"], *(_rounded(result[field], 3) for field in
                                      ("mean_rt_ms", "median_rt_ms", "sd_rt_ms"))]


def _rounded(value: float | None, digits: int) -> float | str:
    return round(value, digits) if value is not None else ""


def _block_results(rows: list[dict]) -> list[list[Any]]:
    table = [["block", "target_trials", *RESULT_HEADERS,
              "omissions", "wrong_or_extra_responses", "early_responses", "late_responses",
              *ACCURACY_HEADERS, "other_errors"]]
    for block in FINAL_BLOCKS:
        group = [row for row in rows if row.get("block") == block]
        if not group:
            continue
        result = summarize_trials(group)
        table.append([block, result["target_trials"], *_results(result),
                      *(result[key] for key in ("omissions", "wrong_or_extra", "early", "late")),
                      result["target_correct_trials"], _rounded(result["target_accuracy_pct"], 2),
                      result["nontarget_trials"], result["nontarget_correct_trials"],
                      _rounded(result["nontarget_accuracy_pct"], 2),
                      result["correct_rt_excluded_n"], result["other_errors"]])
    return table


def _bimodal_results(rows: list[dict]) -> list[list[Any]]:
    groups = defaultdict(list)
    for row in rows:
        if row.get("block") == "bi_modal":
            groups[(row.get("modality", ""), row.get("transition", ""),
                    int(_one(row.get("target_present"))))].append(row)
    table = [["modality", "transition", "target_present", *RESULT_HEADERS]]
    table.extend([*key, *_results(summarize_trials(group))] for key, group in sorted(groups.items()))
    return table


def _cross_results(rows: list[dict]) -> list[list[Any]]:
    table = [["condition", "expected_response", *RESULT_HEADERS]]
    for condition in ("both_targets", "visual_target_only", "audio_target_only", "neither_target"):
        group = [row for row in rows if row.get("block") == "cross_modal"
                 and row.get("cross_modal_condition") == condition]
        if group:
            table.append([condition, "left" if condition == "both_targets" else "right",
                          *_results(summarize_trials(group))])
    return table


def data_quality_metrics(rows: list[dict], info: dict) -> dict:
    """Summarize recorded software timing and storage checks for one session."""
    fields = (
        "task_version", "protocol_revision", "completion_status", "storage_status", "storage_errors",
        "run_error", "audio_backend", "audio_fallback_reason", "stimulus_font",
        "screen_refresh_hz", "screen_refresh_source", "response_reader", "eeg_trigger_enabled", "eeg_trigger_connected",
        "eeg_trigger_sent_count", "eeg_trigger_failure_count", "eeg_trigger_max_send_ms",
        "eeg_trigger_last_error",
    )
    metrics = {field: info.get(field) for field in fields}
    metrics["main_trials_recorded"] = len(rows)
    metrics["main_correct_rt_excluded_n"] = sum(
        _one(row.get("correct")) and row.get("expected_response") in {"left", "right"}
        and valid_rt_ms(row) is None for row in rows
    )
    metrics.update({key: value for key, value in info.items()
                    if key.startswith(("rows_expected.", "rows_saved.")) or key.endswith("_stop_reason")})
    for source, label, aggregate in (
        ("long_frame_count", "main_long_frames", sum),
        ("max_frame_interval_ms", "main_max_frame_interval_ms", max),
        ("audio_flip_delta_ms", "main_max_absolute_audio_flip_delta_ms", max),
        ("onset_slip_ms", "main_max_absolute_onset_slip_ms", max),
        ("actual_visual_mask_duration_ms", "main_median_visual_mask_ms", statistics.median),
    ):
        values = [value for row in rows if (value := number(row.get(source))) is not None]
        if source == "long_frame_count":
            metrics["main_trials_with_long_frames"] = sum(value > 0 for value in values) if values else None
        if source in {"onset_slip_ms", "audio_flip_delta_ms"}:
            values = [abs(value) for value in values]
        metrics[label] = round(aggregate(values), 3) if values else None
    return metrics


def final_summary_sheets(
    rows: list[dict], info_rows: list[dict], warmup_rows: list[dict],
) -> list[tuple]:
    """Create a small allowlisted report; raw columns cannot leak into it."""
    rows = [row for row in rows if not is_warmup_row(row)]
    info = {row["field"]: row.get("value", "") for row in info_rows}
    first = rows[0] if rows else (warmup_rows[0] if warmup_rows else {})
    summary = [["field", "value"]]
    summary.extend([field, first.get(field) or info.get(field, "")]
                   for field in ("participant_id", "session_id", "session_datetime", "protocol_revision"))
    for field in ("task_version", "duration_s", "target_letter",
                  "cognitive_stimulus_duration_ms", "visual_mask_kind", "visual_mask_requested_ms",
                  "fixation_duration_ms", "blank_min_ms", "blank_max_ms",
                  "minimum_valid_rt_ms", "warmup_enabled"):
        value = info.get(field, "")
        if value != "":
            summary.append([field, value])
    for block in MOTOR_BLOCKS:
        for suffix in ("target_valid_trials", "valid_trials"):
            field = f"{block}_{suffix}"
            if field in info:
                summary.append([field, info[field]])
    summary.append(["rt_population", "Correct main responses within the recorded timing limits"])
    summary.append(["shift_cost_population", "Correct target responses; switch minus repeat"])
    summary.append(["cross_modal_comparisons", "Descriptive differences from unisensory baselines"])
    summary.append(["bimodal_randomization", "Independent 50/50 visual/audio choices; no transition quotas"])
    summary.extend([item["field"], item["value"]] for item in compute_final_metrics(rows))
    sheets = [("Summary", summary), ("Block Summary", _block_results(rows))]
    if any(row.get("block") == "bi_modal" for row in rows):
        sheets.append(("Bimodal Transitions", _bimodal_results(rows)))
    if any(row.get("block") == "cross_modal" for row in rows):
        sheets.append(("Cross-modal Conditions", _cross_results(rows)))
    if warmup_rows:
        sheets.append(("Warmup Summary", _block_results(warmup_rows)))
    sheets.append(("Data Quality", [["field", "value"], *data_quality_metrics(rows, info).items()]))
    return sheets

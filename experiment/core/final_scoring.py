"""Final-protocol response scoring, independent of display and audio devices."""

from __future__ import annotations

import math
from typing import Any

from .final_metrics import valid_rt_ms
from .final_timing import pre_onset_interval_ms, response_timing
from .types import MOTOR_BLOCKS, RESPONSE_FINGERS, Response, Trial


def _modality(trial: Trial) -> str:
    if trial.visual_present and trial.audio_present:
        return "mixed"
    if trial.visual_present:
        return "visual"
    if trial.audio_present:
        return "audio"
    return "unknown"


def audio_flip_diagnostic(meta, cfg):
    """Compare software timestamps during scoring, outside the display callback."""
    mode = meta.get("audio_timing_mode")
    if mode != "scheduled_ptb":
        return "", "unscheduled" if mode == "flip_sounddevice" else ""
    try:
        delta = (float(meta.get("_audio_flip_time")) + float(cfg.get("_runtime_flip_epoch_s"))
                 - float(meta.get("audio_scheduled_ptb_s")))
        hz = float(meta.get("refresh_hz") or cfg.get("_final_refresh_hz")
                   or cfg.get("display", {}).get("refresh_hz"))
        if math.isfinite(delta * 1000) and math.isfinite(hz) and hz > 0:
            return round(delta * 1000, 3), "review" if abs(delta) * hz >= .5 else "within_half_frame"
    except (TypeError, ValueError, ArithmeticError):
        pass
    return "", "unavailable"


def score_final_trial(
    trial: Trial,
    response: Response,
    *,
    cfg: dict[str, Any],
    previous_onset_s: float | None = None,
    planned_onset_s: float | None = None,
) -> dict[str, Any]:
    expected = [
        str(key).lower() for key in trial.meta.get("expected_response_keys", [])
    ]
    minimum_rt = float(trial.meta.get("minimum_valid_rt_s", 0.0))
    accepted = sorted(
        (key for key in response.keys if str(key.key).lower() in {"left", "right"}),
        key=lambda key: float(key.rt_s),
    )
    anticipatory = [key for key in accepted if float(key.rt_s) < minimum_rt]
    first = accepted[0] if accepted else None
    actual = [str(first.key).lower()] if first else []
    target_present = bool(trial.meta.get("target_present", 0))
    response_deadline = float(trial.meta["response_deadline_s"])
    timing = response_timing(float(first.rt_s), minimum_rt, response_deadline) if first else "no_response"
    late = timing == "late"
    exact = actual == expected
    correct = int(not anticipatory and exact and not late)
    if timing == "early":
        response_class = "incorrect_response" if target_present else "false_alarm"
        error_type = "early"
        timing_class = "early"
    elif late:
        response_class = "incorrect_response" if target_present else "false_alarm"
        error_type = "late"
        timing_class = "late"
    elif exact:
        response_class = "hit" if target_present else "correct_rejection"
        error_type = "correct"
        timing_class = "valid" if first else "no_response"
    elif actual:
        response_class = "incorrect_response" if target_present else "false_alarm"
        error_type = "commission"
        timing_class = "valid"
    else:
        response_class = "miss" if target_present else "incorrect_response"
        error_type = "omission"
        timing_class = "no_response"

    stim_duration = float(trial.meta["stim_duration_s"])
    exposure_ms = None
    if response.stim_offset_mono_s is not None and response.stim_onset_mono_s is not None:
        elapsed_s = response.stim_offset_mono_s - response.stim_onset_mono_s
        if trial.audio_present and trial.block.value in MOTOR_BLOCKS:
            elapsed_s = min(elapsed_s, stim_duration)
        exposure_ms = round(elapsed_s * 1000, 3)
    target_letter = trial.meta.get("target_letter", cfg["final_protocol"]["target_letter"])
    delta_ms, flip_status = audio_flip_diagnostic(trial.meta, cfg)
    row = {
        "block": trial.block.value,
        "trial_index": trial.trial_index,
        "segment": trial.meta.get("mixed_sequence_segment", ""),
        "segment_parts": trial.meta.get("mixed_sequence_parts", ""),
        "modality": _modality(trial),
        "previous_modality": trial.meta.get("previous_modality", ""),
        "transition": trial.meta.get("transition", ""),
        "visual_letter": trial.visual_value if trial.visual_present else "",
        "audio_letter": trial.audio_value if trial.audio_present else "",
        "target_letter": target_letter,
        "cross_modal_condition": trial.meta.get("cross_modal_condition", ""),
        "target_present": int(trial.meta.get("target_present", 0)),
        "target_rule": trial.meta.get("final_rule", ""),
        "expected_response": "+".join(expected) if expected else "none",
        "instructed_finger": RESPONSE_FINGERS.get(expected[0], "") if len(expected) == 1 else "",
        "eeg_stimulus_code": trial.meta.get("eeg_stimulus_code", ""),
        "responded": int(first is not None),
        "response_count": len(actual),
        "response_keys": ",".join(actual),
        "response_key": first.key if first else "",
        "rt_ms": round(float(first.rt_s) * 1000.0, 3) if first else "",
        "response_class": response_class,
        "timing_class": timing_class,
        "correct": correct,
        "error_type": error_type,
        "anticipatory_response_count": len(anticipatory),
        "anticipatory_response_keys": ",".join(
            str(key.key).lower() for key in anticipatory
        ),
        "stim_duration_s": stim_duration,
        "audio_file_duration_s": trial.meta.get("audio_file_duration_s", ""),
        "visual_mask_duration_s": trial.meta.get("visual_mask_duration_s", 0.0),
        "visual_mask_grid": cfg["final_protocol"].get("visual_mask_grid", 64)
        if float(trial.meta.get("visual_mask_duration_s", 0)) > 0 else "",
        "visual_mask_contrast": cfg["final_protocol"].get("visual_mask_contrast", .35)
        if float(trial.meta.get("visual_mask_duration_s", 0)) > 0 else "",
        "visual_mask_size_scale": "",  # Compatibility with centered-mask CSVs.
        "visual_mask_frames": trial.meta.get("visual_mask_frames", 0),
        "visual_mask_kind": trial.meta.get("visual_mask_kind", ""),
        "visual_mask_seed": trial.meta.get("visual_mask_seed", ""),
        "visual_mask_onset_mono_s": trial.meta.get("visual_mask_onset_mono_s", ""),
        "visual_mask_offset_mono_s": trial.meta.get("visual_mask_offset_mono_s", ""),
        "actual_visual_mask_duration_ms": trial.meta.get("actual_visual_mask_duration_ms", ""),
        "auditory_mask_duration_s": trial.meta.get("auditory_mask_duration_s", 0.0),
        "gap_s": trial.meta.get("gap_s", ""),
        "foreperiod_seed": trial.meta.get("foreperiod_seed", ""),
        "refresh_hz": trial.meta.get("refresh_hz", ""),
        "minimum_valid_rt_s": minimum_rt,
        "gap_anchor": "fixation_offset",
        "response_deadline_s": response_deadline,
        "stim_onset_mono_s": response.stim_onset_mono_s,
        "stim_offset_mono_s": response.stim_offset_mono_s,
        "pre_onset_interval_ms": pre_onset_interval_ms(
            previous_onset_s,
            response.stim_onset_mono_s,
        ),
        "actual_stim_duration_ms": exposure_ms,
        "actual_gap_ms": (
            round(
                (
                    float(response.stim_onset_mono_s)
                    - float(trial.meta["fixation_offset_mono_s"])
                )
                * 1000,
                3,
            )
            if response.stim_onset_mono_s is not None
            and "fixation_offset_mono_s" in trial.meta
            else None
        ),
        "fixation_duration_s": cfg["final_protocol"]["fixation_duration_s"],
        "fixation_onset_mono_s": trial.meta.get("fixation_onset_mono_s", ""),
        "fixation_offset_mono_s": trial.meta.get("fixation_offset_mono_s", ""),
        "actual_fixation_duration_ms": trial.meta.get(
            "actual_fixation_duration_ms", ""
        ),
        "blank_frames": trial.meta.get("blank_frames", ""),
        "premature_restart_count": trial.meta.get("premature_restart_count", 0),
        "raw_keypress_count": sum(
            "keypress" in event.event_type for event in response.events
        ),
        "premature_keypress_count": sum(
            event.event_type == "premature_keypress" for event in response.events
        ),
        "extra_keypress_count": sum(
            event.event_type == "extra_keypress" for event in response.events
        ),
        "audio_flip_delta_ms": delta_ms,
        "audio_flip_status": flip_status,
        "audio_timing_mode": trial.meta.get("audio_timing_mode", "none"),
        "audio_scheduled_ptb_s": trial.meta.get("audio_scheduled_ptb_s", ""),
        "audio_request_mono_s": trial.meta.get("audio_request_mono_s", ""),
        "protocol_revision": cfg["final_protocol"]["revision"],
        "onset_slip_ms": (
            round((response.stim_onset_mono_s - planned_onset_s) * 1000.0, 3)
            if response.stim_onset_mono_s is not None and planned_onset_s is not None
            else None
        ),
        "max_frame_interval_ms": None,
        "long_frame_count": None,
        "final_protocol": "final_v2",
        "phase": trial.meta.get("phase", "main"),
        "is_warmup": int(trial.meta.get("is_warmup", 0)),
        "phase_trial_index": trial.meta.get("phase_trial_index"),
        "visual_target_present": int(trial.visual_value == target_letter) if trial.visual_present else None,
        "audio_target_present": int(trial.audio_value == target_letter) if trial.audio_present else None,
        "response_mono_s": first.t_mono_s if first else None,
        "planned_stim_onset_mono_s": planned_onset_s,
    }
    row["rt_eligible"] = int(valid_rt_ms(row) is not None)
    return row

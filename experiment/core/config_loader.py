"""Load and validate configuration for the current final_v2 task."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict
import yaml
from .utils import assert_file_exists, ensure_dir, resolve_resource_path
from .types import FINAL_PROTOCOL_REVISION, MOTOR_BLOCKS, TASK_VERSION


@dataclass(frozen=True)
class AppConfig:
    raw: Dict[str, Any]


def load_config(config_path: str) -> AppConfig:
    assert_file_exists(config_path, "config")
    with open(resolve_resource_path(config_path), encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle)
    _validate_and_prepare(cfg)
    return AppConfig(raw=cfg)


def _validate_and_prepare(cfg: Dict[str, Any]) -> None:
    for key in ("app", "paths", "keys", "stimuli"):
        if key not in cfg:
            raise ValueError(f"Config missing top-level key: {key}")
    if not str(cfg["app"].get("version", "")).strip():
        raise ValueError("Config missing app.version")
    if str(cfg.get("protocol", "")).strip().lower() != "final_v2":
        raise ValueError("This task requires protocol: final_v2.")
    cfg["app"]["version"] = TASK_VERSION
    cfg["keys"].pop("response_key", None)
    display = cfg.setdefault("display", {})
    if str(display.get("font", "")).replace("_", " ").casefold() in {"", "b nazanin"}:
        display["font"] = "Arial"

    final_cfg = cfg.setdefault("final_protocol", {})
    final_cfg.setdefault("target_letter", cfg["stimuli"].get("target", "B"))
    final_cfg.setdefault("stim_duration_s", 0.3)
    final_cfg.setdefault("visual_mask_duration_s", final_cfg.pop("mask_duration_s", 0.016))
    final_cfg.setdefault("auditory_mask_duration_s", 0.0)
    final_cfg.setdefault("auditory_mask_volume", 0.6)
    final_cfg.pop("visual_mask_size_scale", None)
    final_cfg.setdefault("visual_mask_contrast", 0.35)
    final_cfg.setdefault("visual_mask_grid", 64)
    final_cfg.setdefault("gap_min_s", 0.4)
    final_cfg.setdefault("gap_max_s", 0.7)
    final_cfg.setdefault("fixation_duration_s", cfg.get("timing", {}).get("fixation_duration_s", 0.25))
    final_cfg["revision"] = FINAL_PROTOCOL_REVISION
    motor_codes = cfg.setdefault("eeg", {}).setdefault("codes", {})
    for block, code in zip(MOTOR_BLOCKS, (10, 11, 12, 13)):
        motor_codes.setdefault(block, code)
    final_cfg.setdefault("target_proportion", 0.25)
    final_cfg.setdefault("baseline_trials", 200)
    final_cfg.setdefault("bimodal_trials", 150)
    final_cfg.setdefault("cross_modal_trials", 150)
    final_cfg.pop("transition_quota_each", None)
    final_cfg.setdefault("minimum_valid_rt_s", 0.1)
    final_cfg.setdefault("warmup_enabled", True)
    if not isinstance(final_cfg["warmup_enabled"], bool):
        raise ValueError("final_protocol.warmup_enabled must be true or false.")
    motor_cfg = final_cfg.setdefault("motor", {})
    if "method" not in motor_cfg and "minimum_valid_trials" in motor_cfg:
        motor_cfg["max_attempts"] = 15
    if motor_cfg.get("method", "fixed_valid") != "fixed_valid":
        raise ValueError("This task uses fixed_valid motor calibration.")
    motor_cfg["method"] = "fixed_valid"
    motor_defaults = {
        "valid_responses": 10, "practice_trials": 5, "max_attempts": 15,
        "response_timeout_s": 2.0, "premature_warning_duration_s": 1.0,
    }
    for obsolete in ("minimum_valid_trials", "stability_window", "check_every",
                     "required_stable_checks", "relative_change_threshold", "z_threshold", "max_valid_trials"):
        motor_cfg.pop(obsolete, None)
    for key, value in motor_defaults.items():
        motor_cfg.setdefault(key, value)
    try:
        final_cfg["target_letter"] = str(final_cfg["target_letter"]).strip().upper()
        final_cfg["stim_duration_s"] = float(final_cfg["stim_duration_s"])
        final_cfg["visual_mask_duration_s"] = float(final_cfg["visual_mask_duration_s"])
        final_cfg["auditory_mask_duration_s"] = float(final_cfg["auditory_mask_duration_s"])
        final_cfg["auditory_mask_volume"] = float(final_cfg["auditory_mask_volume"])
        final_cfg["visual_mask_contrast"] = float(final_cfg["visual_mask_contrast"])
        final_cfg["visual_mask_grid"] = int(final_cfg["visual_mask_grid"])
        final_cfg["gap_min_s"] = float(final_cfg["gap_min_s"])
        final_cfg["gap_max_s"] = float(final_cfg["gap_max_s"])
        final_cfg["fixation_duration_s"] = float(final_cfg["fixation_duration_s"])
        final_cfg["target_proportion"] = float(final_cfg["target_proportion"])
        final_cfg["baseline_trials"] = int(final_cfg["baseline_trials"])
        final_cfg["bimodal_trials"] = int(final_cfg["bimodal_trials"])
        final_cfg["cross_modal_trials"] = int(final_cfg["cross_modal_trials"])
        final_cfg["minimum_valid_rt_s"] = float(final_cfg["minimum_valid_rt_s"])
        integer_keys = ("valid_responses", "practice_trials", "max_attempts")
        for key in integer_keys:
            motor_cfg[key] = int(motor_cfg[key])
        motor_cfg["response_timeout_s"] = float(motor_cfg["response_timeout_s"])
        motor_cfg["premature_warning_duration_s"] = float(motor_cfg["premature_warning_duration_s"])
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid final_protocol configuration.") from exc
    if final_cfg["target_letter"] not in cfg["stimuli"].get("letters", []):
        raise ValueError("final_protocol.target_letter must be in stimuli.letters")
    if (not all(math.isfinite(final_cfg[key]) for key in ("stim_duration_s", "visual_mask_duration_s"))
            or final_cfg["stim_duration_s"] <= 0 or final_cfg["visual_mask_duration_s"] < 0):
        raise ValueError("Final stimulus and mask durations are invalid.")
    if not math.isfinite(final_cfg["auditory_mask_duration_s"]) or final_cfg["auditory_mask_duration_s"] < 0:
        raise ValueError("Final auditory mask duration is invalid.")
    if (not all(math.isfinite(final_cfg[key]) for key in ("gap_min_s", "gap_max_s"))
            or final_cfg["gap_min_s"] < 0 or final_cfg["gap_max_s"] < final_cfg["gap_min_s"]):
        raise ValueError("Final gap range is invalid.")
    if not math.isfinite(final_cfg["fixation_duration_s"]) or final_cfg["fixation_duration_s"] <= 0:
        raise ValueError("Final fixation duration must be positive and finite.")
    if not math.isfinite(final_cfg["minimum_valid_rt_s"]) or final_cfg["minimum_valid_rt_s"] < 0:
        raise ValueError("Final minimum_valid_rt_s must be finite and nonnegative.")
    if not math.isfinite(motor_cfg["premature_warning_duration_s"]) or motor_cfg["premature_warning_duration_s"] <= 0:
        raise ValueError("Motor warning duration must be positive and finite.")
    if not 0 < final_cfg["auditory_mask_volume"] <= 1:
        raise ValueError("Final auditory mask volume must be between 0 and 1.")
    if not 0 <= final_cfg["visual_mask_contrast"] <= 1:
        raise ValueError("Final visual mask contrast must be between 0 and 1.")
    if final_cfg["visual_mask_grid"] < 2:
        raise ValueError("Final visual mask grid must contain at least two cells.")
    if not 0 < final_cfg["target_proportion"] < 1:
        raise ValueError("Final target proportion must be between 0 and 1.")
    if any(final_cfg[key] < 0 for key in ("baseline_trials", "bimodal_trials", "cross_modal_trials")):
        raise ValueError("Final trial counts must be non-negative.")
    if final_cfg["bimodal_trials"] % 3 or final_cfg["cross_modal_trials"] % 3:
        raise ValueError("Final mixed-block trial counts must be divisible by three.")
    if motor_cfg["valid_responses"] <= 0 or motor_cfg["practice_trials"] <= 0:
        raise ValueError("Motor response and practice counts must be positive.")
    if motor_cfg["max_attempts"] < motor_cfg["valid_responses"]:
        raise ValueError("Motor attempts must cover the requested valid responses.")
    if not math.isfinite(motor_cfg["response_timeout_s"]) or motor_cfg["response_timeout_s"] <= 0:
        raise ValueError("Final motor response_timeout_s must be positive and finite.")

    letters = [str(letter).strip().upper() for letter in cfg["stimuli"].get("letters", [])]
    # P is intentionally excluded from both visual and auditory task stimuli.
    letters = [letter for letter in letters if letter and letter != "P"]
    if not letters:
        raise ValueError("Config stimuli.letters must contain at least one letter.")
    cfg["stimuli"]["letters"] = letters
    cfg["stimuli"].pop("target", None)


    # Data directories
    eeg = cfg.setdefault("eeg", {})
    audio = cfg.setdefault("audio", {})
    library = str(audio.get("library", "ptb")).strip().lower()
    if library not in {"ptb", "sounddevice"}:
        raise ValueError("audio.library must be ptb or sounddevice.")
    if eeg.get("enabled") and library != "ptb":
        raise ValueError("EEG acquisition requires audio.library: ptb. Disable EEG for SoundDevice.")
    audio["library"] = library
    eeg.setdefault("response_triggers_enabled", True)
    codes = eeg.setdefault("codes", {})
    codes.setdefault("response_left", 60)
    codes.setdefault("response_right", 61)
    if str(cfg.get("protocol", "")).lower() == "final_v2":
        motor_values = [int(codes[block]) for block in MOTOR_BLOCKS]
        other_codes = {int(value) for key, value in codes.items()
                       if key not in MOTOR_BLOCKS and value not in (None, "")}
        if (any(not 1 <= code <= 255 for code in motor_values)
                or len(set(motor_values)) != len(motor_values)
                or other_codes.intersection(motor_values)):
            raise ValueError("Motor EEG codes must be in 1..255 and distinct from all other markers.")
        codes.update(zip(MOTOR_BLOCKS, motor_values))
        bimodal_keys = ("bimodal_visual_target", "bimodal_visual_nontarget",
                        "bimodal_audio_target", "bimodal_audio_nontarget")
        if any(key not in codes for key in bimodal_keys):
            raise ValueError("EEG codes must define all four bimodal modality/target conditions.")
        bimodal_codes = [int(codes[key]) for key in bimodal_keys]
        other_codes = {int(value) for key, value in codes.items()
                       if key not in bimodal_keys and value not in (None, "")}
        if any(not 1 <= value <= 255 for value in bimodal_codes):
            raise ValueError("Bimodal EEG codes must be in 1..255.")
        if len(set(bimodal_codes)) != 4 or other_codes.intersection(bimodal_codes):
            raise ValueError("Bimodal EEG codes must be distinct from each other and other markers.")
        for key, value in zip(bimodal_keys, bimodal_codes):
            codes[key] = value
    if eeg["response_triggers_enabled"]:
        response_codes = [int(codes[key]) for key in ("response_left", "response_right")]
        stimulus_codes = {int(value) for key, value in codes.items()
                          if key not in {"response_left", "response_right"} and value not in (None, "")}
        if any(not 1 <= value <= 255 for value in response_codes):
            raise ValueError("EEG response codes must be in 1..255.")
        if response_codes[0] == response_codes[1] or stimulus_codes.intersection(response_codes):
            raise ValueError("EEG Left/Right response codes must be distinct from each other and stimulus codes.")
        codes["response_left"], codes["response_right"] = response_codes

    cfg["paths"]["data_raw_dir"] = str(ensure_dir(cfg["paths"]["data_raw_dir"]))
    cfg["paths"]["data_summary_dir"] = str(ensure_dir(cfg["paths"]["data_summary_dir"]))


    fixed_bank = resolve_resource_path(
        cfg["paths"].get("fixed_audio_bank_dir", "stimuli/audio_bank")
    )
    if not (fixed_bank / "manifest.json").exists():
        raise FileNotFoundError(
            f"Fixed audio bank manifest not found: {fixed_bank / 'manifest.json'}"
        )
    cfg["paths"]["fixed_audio_bank_dir"] = str(fixed_bank)

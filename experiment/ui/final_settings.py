from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any, Dict

from psychopy import gui



def _font(dlg, font):
    try:
        handle = getattr(dlg, "dlg", None) or getattr(dlg, "_dlg", None)
        if handle is not None and font:
            base = handle.GetFont()
            base.SetFaceName(str(font))
            handle.SetFont(base)
    except Exception:
        pass


def _values(dlg, values, labels):
    """Return field values in label order across PsychoPy GUI versions."""
    raw = (
        values
        if isinstance(values, (list, tuple, dict))
        else getattr(dlg, "data", None)
    )
    if raw is None:
        raise ValueError("No values were returned from settings dialog.")
    normalized = [raw.get(label) for label in labels] if isinstance(raw, dict) else list(raw)
    if len(normalized) != len(labels):
        raise ValueError("Unexpected settings dialog output.")
    return normalized


def _error(message: str, font: str | None):
    dlg = gui.Dlg(title="Error")
    dlg.addText(message)
    _font(dlg, font)
    dlg.show()


def show_final_protocol_settings(cfg: Dict[str, Any]) -> Dict[str, Any] | None:
    updated = deepcopy(cfg)
    final = updated.setdefault("final_protocol", {})
    motor = final.setdefault("motor", {})
    lang = str(updated.get("app", {}).get("language", "en"))
    fa = lang.lower() == "fa"
    labels = [
        "Language:" if not fa else "زبان:",
        "Target letter:" if not fa else "حرف هدف:",
        "Stimulus duration (ms):" if not fa else "مدت محرک (میلی‌ثانیه):",
        "Visual mask duration (ms):" if not fa else "مدت ماسک (میلی‌ثانیه):",
        "Minimum blank after fixation disappears (ms):" if not fa else "حداقل فاصله پس از حذف فیکسشن (میلی‌ثانیه):",
        "Maximum blank after fixation disappears (ms):" if not fa else "حداکثر فاصله پس از حذف فیکسشن (میلی‌ثانیه):",
        "Target percentage:" if not fa else "درصد هدف:",
        "Trials per baseline:" if not fa else "تعداد ترایال هر بیس‌لاین:",
        "Total bimodal trials:" if not fa else "کل ترایال بای‌مدال:",
        "Total cross-modal trials:" if not fa else "کل ترایال کراس‌مدال:",
        "Minimum valid RT (ms):" if not fa else "حداقل RT معتبر (میلی‌ثانیه):",
        "Fixation duration (ms):" if not fa else "مدت فیکسشن (میلی‌ثانیه):",
    ]
    labels.append("Run practice blocks:" if not fa else "اجرای بلوک‌های تمرینی:")
    while True:
        dlg = gui.Dlg(title="Final Protocol Settings")
        initial = [
            lang, final.get("target_letter", "B"), float(final.get("stim_duration_s", .3)) * 1000,
            float(final.get("visual_mask_duration_s", final.get("mask_duration_s", .1))) * 1000,
            float(final.get("gap_min_s", .4)) * 1000, float(final.get("gap_max_s", .7)) * 1000,
            float(final.get("target_proportion", .25)) * 100, final.get("baseline_trials", 200),
            final.get("bimodal_trials", 150), final.get("cross_modal_trials", 150),
            float(final.get("minimum_valid_rt_s", .1)) * 1000,
            float(final.get("fixation_duration_s", .25)) * 1000,
            final.get("warmup_enabled", True),
        ]
        dlg.addField(labels[0], initial=lang, choices=["fa", "en"])
        for label, value in zip(labels[1:], initial[1:]):
            dlg.addField(label, initial=value if isinstance(value, bool) else str(value))
        _font(dlg, updated.get("display", {}).get("font"))
        values = dlg.show()
        if not dlg.OK:
            return None
        try:
            raw = _values(dlg, values, labels)
            if len(raw) != len(labels):
                raise ValueError("Unexpected settings dialog output.")
            language, target = str(raw[0]).strip().lower(), str(raw[1]).strip().upper()
            stim_s, mask_s = float(raw[2]) / 1000, float(raw[3]) / 1000
            gap_min, gap_max = float(raw[4]) / 1000, float(raw[5]) / 1000
            proportion = float(raw[6]) / 100
            baseline_n, bimodal_n, cross_n = int(raw[7]), int(raw[8]), int(raw[9])
            min_rt = float(raw[10]) / 1000
            if language not in {"fa", "en"}:
                raise ValueError("Language must be fa or en.")
            if target not in updated.get("stimuli", {}).get("letters", []):
                raise ValueError("Target must be one of stimuli.letters.")
            if (not all(isfinite(value) for value in (stim_s, mask_s, gap_min, gap_max, min_rt))
                    or stim_s <= 0 or mask_s < 0 or gap_min < 0 or gap_max < gap_min or min_rt < 0):
                raise ValueError("Invalid timing values.")
            fixation_s = float(raw[11]) / 1000
            if not isfinite(fixation_s) or fixation_s <= 0:
                raise ValueError("Fixation duration must be positive and finite.")
            if not 0 < proportion < 1:
                raise ValueError("Target percentage must be between 0 and 100.")
            if min(baseline_n, bimodal_n, cross_n) < 0:
                raise ValueError("Counts must be non-negative.")
            if bimodal_n % 3 or cross_n % 3:
                raise ValueError("Bimodal and cross-modal totals must be divisible by three.")
            updated["app"]["language"] = language
            final.update({
                "target_letter": target, "stim_duration_s": stim_s,
                "visual_mask_duration_s": mask_s,
                "gap_min_s": gap_min, "gap_max_s": gap_max, "fixation_duration_s": fixation_s,
                "target_proportion": proportion, "baseline_trials": baseline_n,
                "bimodal_trials": bimodal_n, "cross_modal_trials": cross_n,
                "minimum_valid_rt_s": min_rt,
                "warmup_enabled": bool(raw[12]),
            })
            break
        except Exception as exc:
            _error(str(exc), updated.get("display", {}).get("font"))

    mask_labels = (
        "Auditory mask duration (ms):",
        "Auditory mask volume (0-1):",
        "Visual mask contrast (0-1):",
        "Visual mask grid:",
    )
    while True:
        dlg = gui.Dlg(title="Mask Settings")
        dlg.addField(mask_labels[0], initial=str(float(final.get("auditory_mask_duration_s", 0.0)) * 1000))
        dlg.addField(mask_labels[1], initial=str(final.get("auditory_mask_volume", .6)))
        dlg.addField(mask_labels[2], initial=str(final.get("visual_mask_contrast", .35)))
        dlg.addField(mask_labels[3], initial=str(final.get("visual_mask_grid", 64)))
        _font(dlg, updated.get("display", {}).get("font"))
        values = dlg.show()
        if not dlg.OK:
            return None
        try:
            raw = _values(dlg, values, mask_labels)
            auditory_duration = float(raw[0]) / 1000
            auditory_volume = float(raw[1])
            mask_contrast = float(raw[2])
            mask_grid = int(raw[3])
            if not isfinite(auditory_duration) or auditory_duration < 0:
                raise ValueError("Auditory mask duration must be finite and nonnegative.")
            if not 0 < auditory_volume <= 1:
                raise ValueError("Auditory mask volume must be between 0 and 1.")
            if not 0 <= mask_contrast <= 1 or mask_grid < 2:
                raise ValueError("Visual mask contrast or grid is invalid.")
            final.update({
                "auditory_mask_duration_s": auditory_duration,
                "auditory_mask_volume": auditory_volume,
                "visual_mask_contrast": mask_contrast,
                "visual_mask_grid": mask_grid,
            })
            break
        except Exception as exc:
            _error(str(exc), updated.get("display", {}).get("font"))

    motor_labels = [
        "Valid responses per motor block:", "Practice trials per motor block:",
        "Maximum main attempts per motor block:", "Motor response timeout (s):",
        "Premature warning duration (s):",
    ]
    while True:
        dlg = gui.Dlg(title="Short Motor Calibration")
        for label, key, default in zip(
            motor_labels,
            ("valid_responses", "practice_trials", "max_attempts", "response_timeout_s", "premature_warning_duration_s"),
            (10, 5, 15, 2.0, 1.0),
        ):
            dlg.addField(label, initial=str(motor.get(key, default)))
        _font(dlg, updated.get("display", {}).get("font"))
        values = dlg.show()
        if not dlg.OK:
            return None
        try:
            raw = _values(dlg, values, motor_labels)
            responses, practice, attempts = (int(raw[i]) for i in range(3))
            timeout_s, warning_s = float(raw[3]), float(raw[4])
            if (not all(isfinite(value) and value > 0 for value in (timeout_s, warning_s))
                    or responses <= 0 or practice <= 0 or attempts < responses):
                raise ValueError("Motor counts and timing limits are inconsistent.")
            motor.clear()
            motor.update(method="fixed_valid", valid_responses=responses, practice_trials=practice,
                         max_attempts=attempts, response_timeout_s=timeout_s,
                         premature_warning_duration_s=warning_s)
            break
        except Exception as exc:
            _error(str(exc), updated.get("display", {}).get("font"))

    return updated

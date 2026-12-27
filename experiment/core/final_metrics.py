from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any

from experiment.core.trial_phase import is_warmup_row


def number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def valid_rt_ms(row: dict[str, Any]) -> float | None:
    """Return the eligible RT from a scored trial, including practice when supplied."""
    rt = number(row.get("rt_ms"))
    minimum = number(row.get("minimum_valid_rt_s"))
    deadline = number(row.get("response_deadline_s"))
    if (str(row.get("correct")) != "1"
            or row.get("timing_class") != "valid"
            or row.get("expected_response") not in {"left", "right"}
            or row.get("error_type") != "correct"
            or (number(row.get("anticipatory_response_count")) or 0) > 0
            or rt is None or rt <= 0 or minimum is None or deadline is None
            or rt + 0.0005 < minimum * 1000 or rt - 0.0005 > deadline * 1000):
        return None
    return rt


def summarize_trials(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rts = []
    errors = Counter()
    correct = targets = correct_targets = excluded_rt = 0
    for row in rows:
        target = str(row.get("target_present")) == "1"
        targets += target
        if str(row.get("correct")) == "1":
            correct += 1
            correct_targets += target
            rt = valid_rt_ms(row)
            if rt is not None:
                rts.append(rt)
            elif row.get("expected_response") in {"left", "right"}:
                excluded_rt += 1
        else:
            timing = row.get("timing_class")
            error = row.get("error_type")
            errors[timing if timing in {"early", "late"} else error] += 1
    trials = len(rows)
    return {
        "trials": trials, "correct_trials": correct,
        "accuracy_pct": 100 * correct / trials if trials else None,
        "target_trials": targets, "target_correct_trials": correct_targets,
        "target_accuracy_pct": 100 * correct_targets / targets if targets else None,
        "nontarget_trials": trials - targets,
        "nontarget_correct_trials": correct - correct_targets,
        "nontarget_accuracy_pct": 100 * (correct - correct_targets) / (trials - targets)
        if trials > targets else None,
        "correct_rt_n": len(rts), "correct_rt_excluded_n": excluded_rt,
        "mean_rt_ms": statistics.mean(rts) if rts else None,
        "median_rt_ms": statistics.median(rts) if rts else None,
        "sd_rt_ms": statistics.stdev(rts) if len(rts) > 1 else None,
        "omissions": errors["omission"], "wrong_or_extra": errors["commission"],
        "early": errors["early"], "late": errors["late"],
        "other_errors": trials - correct - sum(errors[key] for key in ("omission", "commission", "early", "late")),
    }


def compute_final_metrics(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute final-protocol RT summaries from correct target responses."""
    rows = [row for row in rows if not is_warmup_row(row)]
    groups = {
        ("base_visual", ""): "visual_baseline",
        ("base_audio", ""): "auditory_baseline",
        ("bi_modal", "audio_to_visual"): "audio_to_visual",
        ("bi_modal", "visual_to_visual"): "visual_to_visual",
        ("bi_modal", "visual_to_audio"): "visual_to_audio",
        ("bi_modal", "audio_to_audio"): "audio_to_audio",
        ("cross_modal", "both_targets"): "cross_modal_congruent",
    }
    values = {name: [] for name in groups.values()}
    for row in rows:
        block = row.get("block")
        condition = ""
        if block == "bi_modal":
            condition = row.get("transition")
        elif block == "cross_modal":
            condition = row.get("cross_modal_condition")
        name = groups.get((block, condition))
        if name and str(row.get("target_present")) == "1" and (rt := valid_rt_ms(row)) is not None:
            values[name].append(rt)
    medians = {name: statistics.median(rts) if rts else None for name, rts in values.items()}
    metrics = {}
    for name, median in medians.items():
        metrics[f"{name}_median_rt_ms"] = round(median, 3) if median is not None else ""
        metrics[f"{name}_rt_n"] = len(values[name])
    for name, first, second in (
        ("visual_shift_cost_ms", "audio_to_visual", "visual_to_visual"),
        ("auditory_shift_cost_ms", "visual_to_audio", "audio_to_audio"),
        ("visual_cost_vs_unimodal_baseline_ms", "audio_to_visual", "visual_baseline"),
        ("auditory_cost_vs_unimodal_baseline_ms", "visual_to_audio", "auditory_baseline"),
        ("cross_modal_interference_vs_visual_ms", "cross_modal_congruent", "visual_baseline"),
        ("cross_modal_interference_vs_auditory_ms", "cross_modal_congruent", "auditory_baseline"),
    ):
        a, b = medians[first], medians[second]
        metrics[name] = round(a - b, 3) if a is not None and b is not None else ""
    return [{"field": f"final.{name}", "value": value} for name, value in metrics.items()]

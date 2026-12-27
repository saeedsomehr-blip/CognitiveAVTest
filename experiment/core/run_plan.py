"""Participant/operator run plan for the final protocol."""
from __future__ import annotations
from typing import Any

from .final_warmup import FINAL_WARMUP_TRIALS
from .types import MOTOR_BLOCKS


def _fa_digits(value: Any) -> str:
    return str(value).translate(str.maketrans("0123456789.-", "۰۱۲۳۴۵۶۷۸۹٫−"))


def build_resolved_run_plan(cfg: dict[str, Any]) -> dict[str, Any]:
    """Use the validated settings so the preview matches the acquisition stage."""
    final_cfg = cfg["final_protocol"]
    baseline_n = int(final_cfg["baseline_trials"])
    bimodal_n = int(final_cfg["bimodal_trials"])
    cross_n = int(final_cfg["cross_modal_trials"])
    motor_cfg = final_cfg["motor"]
    motor_max = int(motor_cfg["max_attempts"])
    motor_min = int(motor_cfg["valid_responses"])
    motor_warmup = int(motor_cfg["practice_trials"]) if final_cfg["warmup_enabled"] else 0
    warmup_n = FINAL_WARMUP_TRIALS if final_cfg["warmup_enabled"] else 0
    visual_mask = float(final_cfg["visual_mask_duration_s"])
    return {
        "presentation_mode": "fixed",
        "baseline_staircase_enabled": False,
        "final_protocol": True,
        "stimulus_duration_s": float(final_cfg["stim_duration_s"]),
        "mask_duration_s": visual_mask,
        "visual_mask_duration_s": visual_mask,
        "auditory_mask_duration_s": float(final_cfg["auditory_mask_duration_s"]),
        "gap_min_s": float(final_cfg["gap_min_s"]),
        "gap_max_s": float(final_cfg["gap_max_s"]),
        "fixation_duration_s": float(final_cfg["fixation_duration_s"]),
        "blocks": [
            *({"block": block, "enabled": True, "mode": "final", "planned_kind": "variable",
             "planned_trials": "variable", "minimum_trials": motor_min,
             "maximum_trials": motor_max, "warmup_trials": motor_warmup} for block in MOTOR_BLOCKS),
            *({"block": block, "enabled": n > 0, "mode": "fixed", "planned_kind": "fixed",
               "planned_trials": n, "minimum_trials": n, "maximum_trials": n,
               "warmup_trials": warmup_n if n > 0 else 0}
              for block, n in (("base_visual", baseline_n), ("base_audio", baseline_n),
                               ("bi_modal", bimodal_n), ("cross_modal", cross_n))),
        ],
    }


def format_run_plan(plan: dict[str, Any], *, lang: str = "en") -> str:
    fa = str(lang).lower() == "fa"
    names_fa = {
        "motor_audio": "حرکتی شنیداری هدف", "motor_audio_nontarget": "حرکتی شنیداری غیرهدف",
        "motor": "حرکتی هدف", "motor_nontarget": "حرکتی غیرهدف",
        "base_visual": "دیداری پایه", "base_audio": "شنیداری پایه",
        "bi_modal": "بای‌مدال", "cross_modal": "کراس‌مدال",
    }
    names_en = {
        "motor": "Target motor", "motor_nontarget": "Non-target motor",
        "motor_audio": "Auditory target motor", "motor_audio_nontarget": "Auditory non-target motor",
    }
    lines = [
        ("برنامه نهایی اجرای آزمون" if fa else "Resolved Test Run Plan"),
        ("حالت ارائه: ثابت" if fa else
         f"Presentation mode: {plan['presentation_mode']}"),
        "",
    ]
    for block in plan["blocks"]:
        if not block["enabled"]:
            continue
        name = names_fa.get(block["block"], block["block"]) if fa else names_en.get(block["block"], block["block"].replace("_", " ").title())
        if block["planned_kind"] == "variable":
            count = (
                f"از {_fa_digits(block['minimum_trials'])} تا {_fa_digits(block['maximum_trials'])}"
                if fa else f"{block['minimum_trials']}–{block['maximum_trials']}"
            )
        else:
            count = _fa_digits(block["planned_trials"]) if fa else str(block["planned_trials"])
        lines.append(
            f"{name}: {count} ترایال" if fa else f"{name}: {count} trials"
        )
        warmup_count = int(block.get("warmup_trials", 0))
        if warmup_count:
            lines.append(
                f"  + {_fa_digits(warmup_count)} ترایال تمرینی ثبت‌شده، خارج از محاسبات"
                if fa else f"  + {warmup_count} recorded warm-up trials (excluded from scores)"
            )
    lines.extend([
        "",
        (f"Stimulus: {plan['stimulus_duration_s'] * 1000:.0f} ms; visual mask: {plan['mask_duration_s'] * 1000:.0f} ms; "
         f"fixation: {plan['fixation_duration_s'] * 1000:.0f} ms; "
         f"blank after fixation disappears: {plan['gap_min_s'] * 1000:.0f}–{plan['gap_max_s'] * 1000:.0f} ms"),
        "Responses: Arrow Left/Right according to the final protocol.",
        "Bimodal and cross-modal segments alternate.",
    ])
    return "\n".join(lines)

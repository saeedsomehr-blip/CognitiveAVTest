from __future__ import annotations

from typing import Any, Callable

from experiment.core.trial_generator import (
    generate_final_baseline,
    generate_final_bimodal,
    generate_final_cross_modal,
    generate_final_motor,
)
from experiment.core.types import BlockId, MOTOR_BLOCKS, Trial

FINAL_WARMUP_TRIALS = 10


def final_warmup_count(block: str, cfg: dict[str, Any]) -> int:
    if block in MOTOR_BLOCKS:
        return int(cfg["final_protocol"]["motor"].get("practice_trials", 5))
    return FINAL_WARMUP_TRIALS


def generate_final_warmup(block: str, cfg: dict[str, Any], seed: int) -> list[Trial]:
    """Generate independent practice trials with the main block's response rule."""
    final = cfg["final_protocol"]
    common = {"target": final["target_letter"], "letters": cfg["stimuli"]["letters"]}
    cognitive = {**common, "target_proportion": float(final["target_proportion"])}
    if block in MOTOR_BLOCKS:
        trials = generate_final_motor(
            final_warmup_count(block, cfg), seed,
            non_target=block in {BlockId.MOTOR_NONTARGET, BlockId.MOTOR_AUDIO_NONTARGET},
            modality="audio" if block in {BlockId.MOTOR_AUDIO, BlockId.MOTOR_AUDIO_NONTARGET} else "visual",
            **common,
        )
    elif block in {"base_visual", "base_audio"}:
        trials = generate_final_baseline(
            FINAL_WARMUP_TRIALS, seed,
            modality="visual" if block == "base_visual" else "audio", **cognitive,
        )
    elif block == "bi_modal":
        # Use the same unrestricted modality sampling as the main trials.
        trials = generate_final_bimodal(
            FINAL_WARMUP_TRIALS * 3, seed, parts=3, **cognitive,
        )[:FINAL_WARMUP_TRIALS]
    elif block == "cross_modal":
        trials = generate_final_cross_modal(FINAL_WARMUP_TRIALS, seed, **cognitive)
    else:
        raise ValueError(f"Unsupported final warm-up block: {block}")
    for trial in trials:
        trial.meta.update({"phase": "warmup", "is_warmup": 1})
        if block in {"bi_modal", "cross_modal"}:
            trial.meta.update({"mixed_sequence_segment": 1, "mixed_sequence_parts": 1})
    return trials


def run_final_stage(
    *, trials: list[Trial], cfg: dict[str, Any], warmup_seed: int,
    run_main: Callable[[list[Trial]], Any],
    run_warmup: Callable[[list[Trial]], Any], segment: int | None = None,
) -> Any:
    """Practice once before the first enabled segment, then start fresh main trials.

    Each runner displays its own instruction screen. Practice results are kept
    by its logger; only main results are returned to the protocol's metrics.
    """
    if not trials:
        return []
    if cfg["final_protocol"].get("warmup_enabled", True) and segment in (None, 1):
        run_warmup(generate_final_warmup(trials[0].block.value, cfg, warmup_seed))
    return run_main(trials)

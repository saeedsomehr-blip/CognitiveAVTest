"""Seeded generators for the final-protocol blocks."""
from __future__ import annotations
import random
from .types import RESPONSE_FINGERS, Trial, BlockId, TaskMode, Ear

DEFAULT_LETTERS = ["B", "U", "X", "A", "N", "Y", "Z"]
DEFAULT_TARGET = "B"


def _final_non_targets(letters: list[str] | None, target: str) -> list[str]:
    pool = [letter for letter in _normalize_letters(letters) if letter != target]
    if not pool:
        raise ValueError("The final protocol requires at least one non-target letter.")
    return pool

def _final_letter_pool(
    *, n: int, target: str, letters: list[str] | None, target_proportion: float,
    seed: int,
) -> list[str]:
    rng = random.Random(int(seed))
    target = str(target).strip().upper()
    normalized = _normalize_letters(letters)
    if target not in normalized:
        raise ValueError("The final protocol target must be in stimuli.letters.")
    target_n = _target_count(n, target_proportion)
    non_targets = _final_non_targets(normalized, target)
    pool = [target] * target_n
    pool.extend(_balanced_items(non_targets, n - target_n, rng))
    rng.shuffle(pool)
    return pool

def generate_final_motor(
    n: int, seed: int, *, target: str = DEFAULT_TARGET,
    letters: list[str] | None = None, non_target: bool = False,
    modality: str = "visual",
) -> list[Trial]:
    """Generate target-only or non-target-only motor calibration."""
    if modality not in {"visual", "audio"}:
        raise ValueError("Motor modality must be visual or audio.")
    auditory = modality == "audio"
    if auditory:
        block = BlockId.MOTOR_AUDIO_NONTARGET if non_target else BlockId.MOTOR_AUDIO
    else:
        block = BlockId.MOTOR_NONTARGET if non_target else BlockId.MOTOR
    target = str(target).strip().upper()
    rng = random.Random(int(seed))
    response_key = "right" if non_target else "left"
    values = (_balanced_items(_final_non_targets(letters, target), int(n), rng)
              if non_target else [target] * int(n))
    rng.shuffle(values)
    return [
        Trial(
            trial_index=index,
            block=block,
            task_mode=TaskMode.SIMPLE,
            visual_present=not auditory,
            visual_value=None if auditory else value,
            audio_present=auditory,
            audio_value=value if auditory else None,
            audio_ear=Ear.BOTH if auditory else None,
            expect_enter=not non_target,
            meta={
                "target_letter": target,
                "target_present": int(not non_target),
                "expected_response_keys": [response_key],
                "instructed_finger": RESPONSE_FINGERS[response_key],
                "final_rule": "motor_nontarget_right" if non_target else "motor_target_left",
            },
        )
        for index, value in enumerate(values, start=1)
    ]

def generate_final_baseline(
    n: int, seed: int, *, modality: str, target: str = DEFAULT_TARGET,
    letters: list[str] | None = None, target_proportion: float = 0.25,
) -> list[Trial]:
    """Generate a fixed unisensory baseline with an exact nearest target ratio."""
    modality = str(modality).strip().lower()
    if modality not in {"visual", "audio"}:
        raise ValueError("Final baseline modality must be visual or audio.")
    values = _final_letter_pool(
        n=int(n), target=target, letters=letters,
        target_proportion=target_proportion, seed=seed,
    )
    trials: list[Trial] = []
    for index, value in enumerate(values, start=1):
        is_target = value == str(target).strip().upper()
        if modality == "visual":
            trials.append(Trial(
                trial_index=index, block=BlockId.BASE_VISUAL,
                task_mode=TaskMode.SIMPLE, visual_present=True,
                visual_value=value, expect_enter=is_target,
                meta={
                    "target_letter": str(target).strip().upper(),
                    "target_present": int(is_target),
                    "expected_response_keys": ["left"] if is_target else [],
                    "final_rule": "baseline_visual_target_left",
                },
            ))
        else:
            trials.append(Trial(
                trial_index=index, block=BlockId.BASE_AUDIO,
                task_mode=TaskMode.SIMPLE, audio_present=True,
                audio_value=value, audio_ear=Ear.BOTH,
                expect_enter=is_target,
                meta={
                    "target_letter": str(target).strip().upper(),
                    "target_present": int(is_target),
                    "expected_response_keys": ["left"] if is_target else [],
                    "final_rule": "baseline_audio_target_left",
                },
            ))
    return trials

def _final_bimodal_modalities(n: int, seed: int) -> list[str]:
    """Sample each modality independently, without run or transition quotas."""
    n = int(n)
    if n < 0 or n % 3:
        raise ValueError("Bimodal trials must be non-negative and divisible by three.")
    rng = random.Random(int(seed) + 91_771)
    return [rng.choice(("visual", "audio")) for _ in range(n)]

def generate_final_bimodal(
    n: int, seed: int, *, target: str = DEFAULT_TARGET,
    letters: list[str] | None = None, target_proportion: float = 0.25,
    parts: int = 3, transition_quota_each: int = 50,
) -> list[Trial]:
    """Generate three bimodal segments. Older callers may still pass an unused quota."""
    if int(parts) != 3:
        raise ValueError("The final protocol requires exactly three bimodal parts.")
    modalities = _final_bimodal_modalities(n, seed)
    values_by_modality = {
        modality: _final_letter_pool(
            n=modalities.count(modality), target=target, letters=letters,
            target_proportion=target_proportion, seed=seed + (1 if modality == "visual" else 2),
        )
        for modality in {"visual", "audio"}
    }
    cursors = {"visual": 0, "audio": 0}
    trials: list[Trial] = []
    previous_modality = ""
    for index, modality in enumerate(modalities, start=1):
        value = values_by_modality[modality][cursors[modality]]
        cursors[modality] += 1
        is_target = value == str(target).strip().upper()
        part = ((index - 1) // max(1, int(n) // 3)) + 1
        part = min(3, part)
        if (index - 1) % max(1, int(n) // 3) == 0:
            previous_modality = ""
        meta = {
            "target_letter": str(target).strip().upper(),
            "target_present": int(is_target),
            "expected_response_keys": ["left"] if is_target else ["right"],
            "final_rule": "bimodal_target_left_nontarget_right",
            "bimodal_modality": modality,
            "previous_modality": previous_modality,
            "transition": f"{previous_modality}_to_{modality}" if previous_modality else "start",
            "mixed_sequence": "final_bimodal_cross_modal",
            "mixed_sequence_segment": part,
            "mixed_sequence_parts": 3,
        }
        if modality == "visual":
            trial = Trial(
                trial_index=index, block=BlockId.BI_MODAL,
                task_mode=TaskMode.RULE, visual_present=True,
                visual_value=value, expect_enter=is_target, meta=meta,
            )
        else:
            trial = Trial(
                trial_index=index, block=BlockId.BI_MODAL,
                task_mode=TaskMode.RULE, audio_present=True,
                audio_value=value, audio_ear=Ear.BOTH,
                expect_enter=is_target, meta=meta,
            )
        trials.append(trial)
        previous_modality = modality
    return trials

def generate_final_cross_modal(
    n: int, seed: int, *, target: str = DEFAULT_TARGET,
    letters: list[str] | None = None, target_proportion: float = 0.25,
    parts: int = 3,
) -> list[Trial]:
    """Generate simultaneous visual/auditory conjunction and lure trials."""
    if int(parts) != 3:
        raise ValueError("The final protocol requires exactly three cross-modal parts.")
    n = int(n)
    target = str(target).strip().upper()
    non_targets = _final_non_targets(letters, target)
    rng = random.Random(int(seed) + 91_883)
    joint_count = _target_count(n, target_proportion)
    remaining = n - joint_count
    visual_only = remaining // 3
    audio_only = remaining // 3
    neither = remaining - visual_only - audio_only
    conditions = (
        ["both_targets"] * joint_count
        + ["visual_target_only"] * visual_only
        + ["audio_target_only"] * audio_only
        + ["neither_target"] * neither
    )
    rng.shuffle(conditions)
    trials: list[Trial] = []
    for index, condition in enumerate(conditions, start=1):
        if condition == "both_targets":
            visual_value = audio_value = target
        elif condition == "visual_target_only":
            visual_value, audio_value = target, non_targets[rng.randrange(len(non_targets))]
        elif condition == "audio_target_only":
            visual_value, audio_value = non_targets[rng.randrange(len(non_targets))], target
        else:
            visual_value = non_targets[rng.randrange(len(non_targets))]
            audio_value = non_targets[rng.randrange(len(non_targets))]
        part = ((index - 1) // max(1, n // 3)) + 1
        part = min(3, part)
        trials.append(Trial(
            trial_index=index, block=BlockId.CROSS_MODAL,
            task_mode=TaskMode.RULE, visual_present=True,
            visual_value=visual_value, audio_present=True,
            audio_value=audio_value, audio_ear=Ear.BOTH,
            expect_enter=condition == "both_targets",
            meta={
                "target_letter": target,
                "target_present": int(condition == "both_targets"),
                "expected_response_keys": ["left"] if condition == "both_targets" else ["right"],
                "final_rule": "cross_modal_conjunction_left_other_right",
                "cross_modal_condition": condition,
                "mixed_sequence": "final_bimodal_cross_modal",
                "mixed_sequence_segment": part,
                "mixed_sequence_parts": 3,
            },
        ))
    return trials

def _normalize_letters(letters: list[str] | None) -> list[str]:
    normalized = [str(letter).strip().upper() for letter in (letters or DEFAULT_LETTERS)]
    normalized = [letter for letter in normalized if letter]
    if not normalized:
        raise ValueError("At least one stimulus letter is required.")
    return normalized

def _target_count(n: int, proportion: float = 1.0 / 3.0) -> int:
    """Nearest whole-trial target count (round half up)."""
    if n < 0:
        raise ValueError("Trial count cannot be negative.")
    return int((n * float(proportion)) + 0.5)

def _balanced_items(items: list, n: int, rng: random.Random) -> list:
    base = n // len(items)
    rem = n % len(items)

    pool = []
    for item in items:
        pool.extend([item] * base)

    shuffled_items = list(items)
    rng.shuffle(shuffled_items)
    pool.extend(shuffled_items[:rem])
    return pool

from __future__ import annotations

import hashlib
import random
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable

from psychopy import core, visual
from psychopy.hardware import keyboard

from experiment.core.event_rows import response_event_rows, trigger_event_rows
from experiment.core.i18n_loader import load_strings
from experiment.core.final_scoring import score_final_trial as _score_trial
from experiment.core.final_session import write_final_session_metadata
from experiment.core.eeg_trigger import EEGTrigger
from experiment.core.logger import EventLogger, TrialLogger
from experiment.core.motor_stability import motor_stop_factory
from experiment.core.stimuli_factory import StimuliFactory
from experiment.core.trial_generator import (
    generate_final_baseline,
    generate_final_bimodal,
    generate_final_cross_modal,
    generate_final_motor,
)
from experiment.core.types import FINAL_BLOCKS, MOTOR_BLOCKS, Trial
from experiment.core.visual_mask import VISUAL_MASK_KIND, static_noise_image
from experiment.core.workbook import write_summary_report_workbook
from experiment.ui.screens import INSTRUCTION_FONT, show_message_and_wait, _rtl_fa
from experiment.core.final_trial_runtime import FinalTrialRuntime
from experiment.core.final_warmup import FINAL_WARMUP_TRIALS, final_warmup_count, run_final_stage


def _frame_stats(
    intervals: list[float], start: int, end: int, refresh_hz: float
) -> dict[str, Any]:
    measured = intervals[start:end]
    maximum = max(measured, default=None)
    threshold = 1.5 / refresh_hz
    return {
        "max_frame_interval_ms": round(maximum * 1000.0, 3) if maximum is not None else None,
        "long_frame_count": sum(interval > threshold for interval in measured),
    }


def _write_trial_events(event_logger, trial, resp, records, *, scored):
    if resp is not None:
        event_logger.write_rows(response_event_rows(trial=trial, resp=resp))
    if records:
        event_logger.write_rows(trigger_event_rows(trial, records, resp, scored=scored))


def _final_trigger_code(trial: Trial, cfg: dict[str, Any]) -> int | None:
    codes = cfg.get("eeg", {}).get("codes", {})
    block = trial.block.value
    if block in MOTOR_BLOCKS:
        key = block
    elif block == "base_visual":
        key = (
            "base_visual_target"
            if trial.meta.get("target_present")
            else "base_visual_nontarget"
        )
    elif block == "base_audio":
        key = (
            "base_audio_target"
            if trial.meta.get("target_present")
            else "base_audio_nontarget"
        )
    elif block == "bi_modal":
        modality = trial.meta.get("bimodal_modality")
        if modality not in {"visual", "audio"}:
            raise ValueError(f"Invalid bimodal EEG modality: {modality!r}")
        condition = "target" if trial.meta.get("target_present") else "nontarget"
        key = f"bimodal_{modality}_{condition}"
    elif block == "cross_modal":
        key = f"cross_modal_{trial.meta.get('cross_modal_condition', 'neither_target')}"
    else:
        return None
    value = codes.get(key)
    return int(value) if value not in (None, "") else None


def _stimulus_trigger_callback(eeg_trigger, code, runtime):
    if eeg_trigger is None or code is None or not eeg_trigger.enabled:
        return None

    def send():
        eeg_trigger.send(
            code, mono_s=core.getTime(),
            stimulus_onset_s=runtime.current_response.stim_onset_mono_s,
        )

    return send


def _safe_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value).strip()).strip("._-")
    return token or "unknown"


def _unique_run_base(participant: str, minute: str, directories: list[Path]) -> str:
    base = f"Run-{participant}-{minute}"
    candidate = base
    suffix = 2
    while any(any(directory.glob(f"{candidate}-*")) for directory in directories):
        candidate = f"{base}-{suffix:02d}"
        suffix += 1
    return candidate


def _decorate_timing(
    trials: list[Trial],
    *,
    cfg: dict[str, Any],
    seed: int,
    refresh_hz: float | None,
) -> None:
    final_cfg = cfg["final_protocol"]
    minimum = float(final_cfg["gap_min_s"])
    maximum = float(final_cfg["gap_max_s"])
    stim_duration = float(final_cfg["stim_duration_s"])
    visual_mask_duration = float(final_cfg["visual_mask_duration_s"])
    auditory_mask_duration = float(final_cfg.get("auditory_mask_duration_s", 0.0))
    for trial in trials:
        material = f"{int(seed)}:{trial.block.value}:{trial.trial_index}".encode()
        local_seed = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
        rng = random.Random(local_seed)
        gap = minimum if minimum == maximum else rng.uniform(minimum, maximum)
        trial.meta.update(
            {
                "foreperiod_seed": local_seed,
                "stim_duration_s": stim_duration,
                "visual_mask_duration_s": visual_mask_duration if trial.visual_present else 0.0,
                "auditory_mask_duration_s": auditory_mask_duration if trial.audio_present else 0.0,
                "gap_s": round(gap, 6),
                "isi_s": round(gap, 6),
                "response_deadline_s": round(
                    stim_duration
                    + max(visual_mask_duration, auditory_mask_duration)
                    + float(final_cfg["fixation_duration_s"])
                    + gap,
                    6,
                ),
                "refresh_hz": refresh_hz or "",
                "minimum_valid_rt_s": float(final_cfg["minimum_valid_rt_s"]),
            }
        )


def _show_instruction(*, win, kb, cfg, strings, key, phase="main") -> None:
    text = strings.get(key).format(target=cfg["final_protocol"]["target_letter"])
    if phase == "warmup":
        kind = "motor" if key.startswith("final_motor") else "cognitive"
        count = str(final_warmup_count(kind, cfg))
        if strings.lang == "fa":
            digits = str.maketrans("0123456789", "".join(chr(0x06F0 + i) for i in range(10)))
            count = count.translate(digits)
        text = strings.get("final_practice_intro").format(count=count) + "\n\n" + text
    continue_key, quit_key = cfg["keys"]["ui_continue"], cfg["keys"]["ui_quit"]
    footer = "   |   ".join((
        strings.get("continue").format(key=continue_key.title()),
        strings.get("quit_hint").format(key=quit_key.title()),
    ))
    show_message_and_wait(
        win=win, kb=kb, message=text, footer=footer,
        continue_key=continue_key, quit_key=quit_key, text_height=0.06,
        wrap_width=2.20, lang=strings.lang,
        font=INSTRUCTION_FONT,
        text_color=cfg.get("display", {}).get("text_color", "white"),
    )


def _preload_audio(
    factory: StimuliFactory, letters: list[str], duration_s: float
) -> dict[str, tuple[Any, float]]:
    """One fixed duration per session. Timed trials only index this mapping."""
    return {
        letter: factory.load_letter(letter, duration_s)
        for letter in sorted({str(value).strip().upper() for value in letters})
    }


def _preload_visual_masks(win: visual.Window, cfg: dict, trials: list[Trial]) -> dict:
    """Build and submit the current stage's textures before displaying instructions."""
    final_cfg = cfg["final_protocol"]
    grid = int(final_cfg.get("visual_mask_grid", 64))
    contrast = float(final_cfg.get("visual_mask_contrast", 0.35))
    masks = {}
    for trial in trials:
        if not trial.visual_present or trial.meta["visual_mask_duration_s"] <= 0:
            continue
        seed = int(trial.meta["foreperiod_seed"])
        trial.meta.update(visual_mask_seed=seed, visual_mask_kind=VISUAL_MASK_KIND)
        mask = visual.ImageStim(
            win=win, image=static_noise_image(grid, contrast, seed),
            units="norm", size=(2.0, 2.0), pos=(0.0, 0.0),
            interpolate=False, autoLog=False,
        )
        mask.draw()
        masks[trial.trial_index] = mask.draw
    if masks:
        win.clearBuffer()
    return masks


def _runtime_cache(*, cfg, win, kb, strings, factory, cache, warning_key=None, eeg_trigger=None):
    vis = cache.get("visual_stimuli")
    if vis is None:
        vis = factory.create_visual_stimuli()
        cache["visual_stimuli"] = vis
    warning_draw = None
    motor_error_draw = None
    if warning_key:
        warning = cache.get(warning_key)
        if warning is None:
            message = strings.get(warning_key)
            if strings.lang == "fa":
                message = _rtl_fa(message, line_width=42)
            lines = message.split("\n")
            warning = [
                visual.TextStim(
                    win=win,
                    text=line,
                    height=0.06,
                    wrapWidth=2.5,
                    pos=(0, ((len(lines) - 1) / 2 - index) * 0.09),
                    font=INSTRUCTION_FONT,
                    color=cfg.get("display", {}).get("text_color", "white"),
                    autoLog=False,
                )
                for index, line in enumerate(lines)
            ]
            for line in warning:
                line.draw()
            win.clearBuffer()
            cache[warning_key] = warning

        def warning_draw():
            for line in warning:
                line.draw()

        error_stimuli = cache.get("motor_error_stimuli")
        if error_stimuli is None:
            error_stimuli = {}
            for key in ("left", "right"):
                message = strings.get(f"final_motor_wrong_key_{key}")
                if strings.lang == "fa":
                    message = _rtl_fa(message, line_width=60)
                error_stimuli[key] = visual.TextStim(
                    win=win, text=message, height=0.04, pos=(0, -0.23), wrapWidth=2.5,
                    font=INSTRUCTION_FONT,
                    color=cfg.get("display", {}).get("text_color", "white"),
                    autoLog=False,
                )
                error_stimuli[key].draw()
            win.clearBuffer()
            cache["motor_error_stimuli"] = error_stimuli

        def motor_error_draw(key):
            error_stimuli[key].draw()

    return vis, FinalTrialRuntime(
        win=win, kb=kb, now=core.getTime, cfg=cfg, warning_draw=warning_draw,
        eeg_trigger=eeg_trigger, motor_error_draw=motor_error_draw,
    )


def _run_trials(
    *,
    trials: list[Trial],
    cfg: dict[str, Any],
    win: visual.Window,
    kb: keyboard.Keyboard,
    logger: TrialLogger,
    event_logger: EventLogger,
    strings,
    factory: StimuliFactory,
    cache: dict[str, Any],
    instruction_key: str,
    stop_predicate=None,
    eeg_trigger: EEGTrigger | None = None,
) -> None:
    if not trials:
        return
    vis, runtime = _runtime_cache(
        cfg=cfg, win=win, kb=kb, strings=strings, factory=factory, cache=cache,
        eeg_trigger=eeg_trigger,
    )
    mask_draws = _preload_visual_masks(win, cfg, trials)
    auditory_mask = cache.get("auditory_mask")
    _show_instruction(
        win=win, kb=kb, cfg=cfg, strings=strings, key=instruction_key,
        phase=trials[0].meta.get("phase", "main"),
    )
    kb.clearEvents()
    completed_trials = []
    frame_end = 0
    trial = None
    interrupted = None

    win.recordFrameIntervals = True
    try:
        runtime.start_reader()
        for trial in trials:
            runtime.current_response = None
            preceding = completed_trials[-1] if completed_trials else None
            previous = preceding[1] if preceding is not None else None
            # The interval ending at this trial's first fixation completes
            # the preceding trial's last post-stimulus frame.
            frame_start = len(win.frameIntervals) + int(preceding is not None)
            sound = None
            draw = vis.letters[trial.visual_value].draw if trial.visual_present else None
            if trial.audio_present:
                sound, trial.meta["audio_file_duration_s"] = cache["letter_audio"][trial.audio_value]
            trial_auditory_mask = auditory_mask if trial.audio_present else None
            code = _final_trigger_code(trial, cfg)
            trial.meta["eeg_stimulus_code"] = code if code is not None else ""
            callback = _stimulus_trigger_callback(eeg_trigger, code, runtime)
            try:
                resp = runtime.cognitive(
                    trial,
                    vis.fixation_stim.draw,
                    draw,
                    mask_draws.get(trial.trial_index),
                    previous=previous,
                    sound=sound,
                    auditory_mask=trial_auditory_mask,
                    callback=callback,
                )
            finally:
                for asset in (sound, trial_auditory_mask):
                    if asset is not None:
                        asset.stop()
            if preceding is not None:
                preceding[0].meta["response_deadline_s"] = float(
                    resp.stim_onset_mono_s
                ) - float(previous.stim_onset_mono_s)
            completed_trials.append((
                trial,
                resp,
                previous.stim_onset_mono_s if previous else None,
                eeg_trigger.drain_records() if eeg_trigger is not None else [],
                frame_start,
            ))
            frame_end = len(win.frameIntervals)
            if eeg_trigger is not None and eeg_trigger.last_error and eeg_trigger.fail_if_unavailable:
                runtime.flip(resp)
                raise RuntimeError(eeg_trigger.last_error)
        runtime.finish(trial, resp, vis.fixation_stim.draw)
        frame_end = len(win.frameIntervals)
    except BaseException as exc:
        current = runtime.current_response
        last = completed_trials[-1] if completed_trials else None
        if trial is not None and (last is None or current is not last[1]):
            records = eeg_trigger.drain_records() if eeg_trigger is not None else []
            interrupted = (trial, current, records)
        if last is not None:
            last[0].meta["response_deadline_s"] = max(
                0.0, core.getTime() - float(last[1].stim_onset_mono_s)
            )
        if isinstance(exc, KeyboardInterrupt) and current is not None:
            runtime.flip(current)
        frame_end = min(frame_end + 1, len(win.frameIntervals))
        raise
    finally:
        runtime.stop_reader()
        win.recordFrameIntervals = False
        # Score and save after completing the frame sequence for this stage.
        try:
            for index, (trial, resp, preceding_onset, records, start) in enumerate(completed_trials):
                end = completed_trials[index + 1][-1] if index + 1 < len(completed_trials) else frame_end
                row = _score_trial(
                    trial, resp, cfg=cfg, previous_onset_s=preceding_onset,
                    planned_onset_s=trial.meta["planned_stim_onset_mono_s"],
                )
                row.update(_frame_stats(win.frameIntervals, start, end, runtime.hz))
                logger.write_row(row)
                _write_trial_events(event_logger, trial, resp, records, scored=True)
            if interrupted is not None:
                _write_trial_events(event_logger, *interrupted, scored=False)
        finally:
            win.frameIntervals.clear()


def _run_motor_trials(
    *,
    trials: list[Trial],
    cfg: dict[str, Any],
    win: visual.Window,
    kb: keyboard.Keyboard,
    logger: TrialLogger,
    event_logger: EventLogger,
    strings,
    factory: StimuliFactory,
    cache: dict[str, Any],
    stop_predicate: Callable[[dict[str, Any], list[dict[str, Any]]], bool],
    eeg_trigger: EEGTrigger | None = None,
) -> list[dict[str, Any]]:
    vis, runtime = _runtime_cache(
        cfg=cfg,
        win=win,
        kb=kb,
        strings=strings,
        factory=factory,
        cache=cache,
        warning_key=("final_motor_audio_premature_warning" if trials[0].audio_present
                     else "final_motor_premature_warning"),
        eeg_trigger=eeg_trigger,
    )
    _show_instruction(
        win=win, kb=kb, cfg=cfg, strings=strings,
        key=f"final_{trials[0].block.value}_instruction",
        phase=trials[0].meta.get("phase", "main"),
    )
    kb.clearEvents()
    rows = []
    completed_trials = []
    previous_onset = None
    trial = None
    interrupted = None
    win.recordFrameIntervals = True
    try:
        runtime.start_reader()
        for trial in trials:
            runtime.current_response = None
            frame_start = len(win.frameIntervals)
            timeout = float(cfg["final_protocol"]["motor"]["response_timeout_s"])
            trial.meta.update(
                {
                    "response_deadline_s": timeout,
                    "stim_duration_s": timeout,
                    "visual_mask_duration_s": 0.0,
                    "auditory_mask_duration_s": 0.0,
                }
            )
            sound = None
            draw = None
            if trial.visual_present:
                draw = vis.letters[trial.visual_value].draw
            if trial.audio_present:
                sound, trial.meta["audio_file_duration_s"] = cache["letter_audio"][trial.audio_value]
                trial.meta["stim_duration_s"] = min(timeout, trial.meta["audio_file_duration_s"])
            code = _final_trigger_code(trial, cfg)
            trial.meta["eeg_stimulus_code"] = code if code is not None else ""
            callback = _stimulus_trigger_callback(eeg_trigger, code, runtime)
            resp = runtime.motor(
                trial, vis.fixation_stim.draw, draw, callback=callback, sound=sound,
            )
            row = _score_trial(
                trial,
                resp,
                cfg=cfg,
                previous_onset_s=previous_onset,
                planned_onset_s=trial.meta["planned_stim_onset_mono_s"],
            )
            rows.append(row)
            records = eeg_trigger.drain_records() if eeg_trigger is not None else []
            completed_trials.append((trial, resp, records, frame_start, len(win.frameIntervals)))
            if eeg_trigger is not None and eeg_trigger.last_error and eeg_trigger.fail_if_unavailable:
                raise RuntimeError(eeg_trigger.last_error)
            previous_onset = resp.stim_onset_mono_s
            if stop_predicate(row, rows):
                break
    except BaseException as exc:
        current = runtime.current_response
        if trial is not None and (not completed_trials or current is not completed_trials[-1][1]):
            records = eeg_trigger.drain_records() if eeg_trigger is not None else []
            interrupted = (trial, current, records)
        if isinstance(exc, KeyboardInterrupt) and current is not None:
            runtime.flip(current)
        raise
    finally:
        runtime.stop_reader()
        win.recordFrameIntervals = False
        try:
            for row, (trial, resp, records, start, end) in zip(rows, completed_trials):
                row.update(_frame_stats(win.frameIntervals, start, end, runtime.hz))
                logger.write_row(row)
                _write_trial_events(event_logger, trial, resp, records, scored=True)
            if interrupted is not None:
                _write_trial_events(event_logger, *interrupted, scored=False)
        finally:
            win.frameIntervals.clear()
    return rows


def run_final_protocol(
    *,
    cfg: dict[str, Any],
    win: visual.Window,
    kb: keyboard.Keyboard,
    participant_id: str,
    refresh_hz: float | None = None,
    config_path: str = "",
) -> dict[str, Any]:
    """Run the confirmed final CognitiveAV protocol and write all artifacts."""
    final_cfg = cfg["final_protocol"]
    refresh_hz = float(refresh_hz or cfg.get("display", {}).get("refresh_hz", 60.0))
    strings = load_strings(cfg["app"]["language"])
    seed = secrets.randbits(32)
    participant = _safe_token(participant_id)
    stamp = time.strftime("%Y%m%d_%H%M")
    raw_dir = Path(cfg["paths"]["data_raw_dir"]) / participant
    summary_dir = Path(cfg["paths"]["data_summary_dir"]) / participant
    event_dir = (
        Path(cfg.get("paths", {}).get("data_events_dir", "data/events")) / participant
    )
    run_base = _unique_run_base(participant, stamp, [raw_dir, summary_dir, event_dir])
    context = {
        "participant_id": participant_id,
        "session_id": run_base,
        "session_datetime": time.strftime("%Y-%m-%d %H:%M:%S"),
        "phase": "main",
        "is_warmup": 0,
        "session_seed": seed,
        "task_version": cfg["app"]["version"],
        "protocol_revision": final_cfg["revision"],
    }
    try:
        eeg_trigger = EEGTrigger.from_config(cfg)
    except RuntimeError as exc:
        # EEG is optional for task execution.  Give the operator an explicit
        # choice instead of allowing a missing/occupied serial port to crash
        # the session before the first trial.
        show_message_and_wait(
            win=win,
            kb=kb,
            message=(
                "Could not connect to EEG.\n\n"
                "Would you like to continue without EEG?\n\n"
                "Press Space to continue, or Q to quit.\n\n"
                f"Details: {exc}"
            ),
            continue_key=str(cfg["keys"].get("ui_continue", "space")),
            quit_key=str(cfg["keys"].get("ui_quit", "q")),
            text_height=0.05,
            lang="en",
            font=cfg.get("display", {}).get("font"),
            text_color=cfg.get("display", {}).get("text_color", "white"),
        )
        eeg_trigger = EEGTrigger({"enabled": False})
    logger = TrialLogger(raw_dir, filename_prefix=f"{run_base}-raw", context=context)
    event_logger = EventLogger(
        event_dir, filename_prefix=f"{run_base}-events", context=context
    )
    warmup_logger = warmup_event_logger = None
    if final_cfg.get("warmup_enabled", True):
        warmup_context = {**context, "phase": "warmup", "is_warmup": 1}
        warmup_logger = TrialLogger(
            raw_dir, filename_prefix=f"{run_base}-warmup", context=warmup_context
        )
        warmup_event_logger = EventLogger(
            event_dir, filename_prefix=f"{run_base}-warmup-events", context=warmup_context
        )
    cache: dict[str, Any] = {}
    run_started = time.time()
    completed = False
    run_error: Exception | None = None
    eeg_connected_at_end = eeg_trigger.available
    cfg["_final_refresh_hz"] = refresh_hz or cfg.get("display", {}).get(
        "refresh_hz", 60
    )
    motor_states: dict[str, dict[str, Any]] = {block: {} for block in MOTOR_BLOCKS}

    def _run_stage(*, trials, segment=None, **kwargs):
        runner = _run_motor_trials if "stop_predicate" in kwargs else _run_trials
        block = trials[0].block.value if trials else ""
        seed_offset = {"motor": 101, "motor_nontarget": 106, "motor_audio": 107,
                       "motor_audio_nontarget": 108, "base_visual": 102, "base_audio": 103,
                       "bi_modal": 104, "cross_modal": 105}.get(block, 100)

        def acquire(stage_trials, stage_kwargs):
            for index, trial in enumerate(stage_trials, start=stage_kwargs["logger"].attempted + 1):
                trial.meta["phase_trial_index"] = index
            try:
                return runner(trials=stage_trials, **stage_kwargs)
            finally:
                stage_kwargs["logger"].checkpoint()
                stage_kwargs["event_logger"].checkpoint()

        def practice(practice_trials):
            _decorate_timing(
                practice_trials, cfg=cfg, seed=seed + seed_offset + 10,
                refresh_hz=refresh_hz,
            )
            practice_kwargs = {**kwargs, "logger": warmup_logger,
                               "event_logger": warmup_event_logger}
            if runner is _run_motor_trials:
                # Practice never updates the main motor calibration.
                practice_kwargs["stop_predicate"] = lambda *_: False
            return acquire(practice_trials, practice_kwargs)

        return run_final_stage(
            trials=trials, cfg=cfg, warmup_seed=seed + seed_offset,
            segment=segment, run_warmup=practice,
            run_main=lambda main_trials: acquire(main_trials, kwargs),
        )

    try:
        factory = StimuliFactory(win, cfg)
        cache["letter_audio"] = _preload_audio(
            factory, cfg["stimuli"]["letters"], float(final_cfg["stim_duration_s"]),
        )
        if final_cfg["auditory_mask_duration_s"] > 0 and any(
            final_cfg[key] > 0 for key in ("baseline_trials", "bimodal_trials", "cross_modal_trials")
        ):
            cache["auditory_mask"] = factory.get_auditory_mask_sound(
                duration_s=final_cfg["auditory_mask_duration_s"],
                volume=final_cfg["auditory_mask_volume"],
            )
        for modality, non_target, offset in (
            ("visual", False, 1), ("visual", True, 6),
            ("audio", False, 7), ("audio", True, 8),
        ):
            motor_trials = generate_final_motor(
                int(final_cfg["motor"]["max_attempts"]), seed + offset,
                target=final_cfg["target_letter"], letters=cfg["stimuli"]["letters"],
                modality=modality, non_target=non_target,
            )
            _decorate_timing(motor_trials, cfg=cfg, seed=seed + offset + 10, refresh_hz=refresh_hz)
            stop_predicate, motor_states[motor_trials[0].block.value] = motor_stop_factory(cfg)
            _run_stage(
                trials=motor_trials, cfg=cfg, win=win, kb=kb, logger=logger,
                event_logger=event_logger, strings=strings, factory=factory, cache=cache,
                stop_predicate=stop_predicate, eeg_trigger=eeg_trigger,
            )
            del motor_trials

        visual_trials = generate_final_baseline(
            int(final_cfg["baseline_trials"]),
            seed + 2,
            modality="visual",
            target=final_cfg["target_letter"],
            letters=cfg["stimuli"]["letters"],
            target_proportion=float(final_cfg["target_proportion"]),
        )
        _decorate_timing(visual_trials, cfg=cfg, seed=seed + 12, refresh_hz=refresh_hz)
        _run_stage(
            trials=visual_trials,
            cfg=cfg,
            win=win,
            kb=kb,
            logger=logger,
            event_logger=event_logger,
            strings=strings,
            factory=factory,
            cache=cache,
            instruction_key="final_visual_baseline_instruction",
            eeg_trigger=eeg_trigger,
        )
        del visual_trials

        audio_trials = generate_final_baseline(
            int(final_cfg["baseline_trials"]),
            seed + 3,
            modality="audio",
            target=final_cfg["target_letter"],
            letters=cfg["stimuli"]["letters"],
            target_proportion=float(final_cfg["target_proportion"]),
        )
        _decorate_timing(audio_trials, cfg=cfg, seed=seed + 13, refresh_hz=refresh_hz)
        _run_stage(
            trials=audio_trials,
            cfg=cfg,
            win=win,
            kb=kb,
            logger=logger,
            event_logger=event_logger,
            strings=strings,
            factory=factory,
            cache=cache,
            instruction_key="final_audio_baseline_instruction",
            eeg_trigger=eeg_trigger,
        )
        del audio_trials

        bimodal = generate_final_bimodal(
            int(final_cfg["bimodal_trials"]),
            seed + 4,
            target=final_cfg["target_letter"],
            letters=cfg["stimuli"]["letters"],
            target_proportion=float(final_cfg["target_proportion"]),
            parts=3,
        )
        cross_modal = generate_final_cross_modal(
            int(final_cfg["cross_modal_trials"]),
            seed + 5,
            target=final_cfg["target_letter"],
            letters=cfg["stimuli"]["letters"],
            target_proportion=float(final_cfg["target_proportion"]),
            parts=3,
        )
        bi_size, cross_size = len(bimodal) // 3, max(1, len(cross_modal) // 3)
        for segment in range(1, 4):
            bi_chunk = bimodal[:bi_size]
            del bimodal[:bi_size]
            _decorate_timing(bi_chunk, cfg=cfg, seed=seed + 14, refresh_hz=refresh_hz)
            _run_stage(
                trials=bi_chunk,
                cfg=cfg,
                win=win,
                kb=kb,
                logger=logger,
                event_logger=event_logger,
                strings=strings,
                factory=factory,
                cache=cache,
                instruction_key="final_bimodal_segment_instruction",
                segment=segment,
                eeg_trigger=eeg_trigger,
            )
            del bi_chunk

            take = cross_size if segment < 3 else len(cross_modal)
            cross_chunk = cross_modal[:take]
            del cross_modal[:take]
            _decorate_timing(cross_chunk, cfg=cfg, seed=seed + 15, refresh_hz=refresh_hz)
            _run_stage(
                trials=cross_chunk,
                cfg=cfg,
                win=win,
                kb=kb,
                logger=logger,
                event_logger=event_logger,
                strings=strings,
                factory=factory,
                cache=cache,
                instruction_key="final_cross_modal_segment_instruction",
                segment=segment,
                eeg_trigger=eeg_trigger,
            )
            del cross_chunk
        completed = True
    except KeyboardInterrupt:
        completed = False
    except Exception as exc:
        run_error = exc
        completed = False
    finally:
        eeg_connected_at_end = eeg_trigger.available
        win.recordFrameIntervals = False
        logger.close()
        event_logger.close()
        if warmup_logger is not None:
            warmup_logger.close()
            warmup_event_logger.close()
        eeg_trigger.close()

    # Reconcile the saved CSVs after acquisition, including partial sessions.
    all_rows = logger.read_saved_rows()
    warmup_rows = warmup_logger.read_saved_rows() if warmup_logger is not None else []
    csv_exports = {"main_trials": logger, "main_events": event_logger}
    event_counts = {"main_events": event_logger.count_saved_rows()}
    if warmup_logger is not None:
        csv_exports.update(warmup_trials=warmup_logger, warmup_events=warmup_event_logger)
        event_counts["warmup_events"] = warmup_event_logger.count_saved_rows()
    saved_counts = {"main_trials": len(all_rows), "warmup_trials": len(warmup_rows), **event_counts}
    storage_errors = [f"{name}: {error}" for name, export in csv_exports.items() for error in export.errors]
    storage_status = "ok"
    if storage_errors:
        storage_status = ("error" if any(export.errors and not export.recovered for export in csv_exports.values())
                          else "recovered")
    for block, state in motor_states.items():
        saved = [row for row in all_rows if row.get("block") == block]
        if not saved:
            state["reason"] = "not_started"
        elif state.get("reason") == "maximum_attempts" and len(saved) < int(final_cfg["motor"]["max_attempts"]):
            state["reason"] = "interrupted"
        state["completed_trials"] = len(saved)
        state["valid_trials"] = sum(str(row.get("correct")) == "1" and row.get("rt_ms") not in (None, "") for row in saved)

    info_rows = [
        {"field": "protocol", "value": "final_v2"},
        {"field": "stimulus_font", "value": cfg.get("display", {}).get("font", "Arial")},
        {"field": "storage_status", "value": storage_status},
        {"field": "storage_errors", "value": " | ".join(storage_errors)},
        {"field": "gap_anchor", "value": "fixation_offset"},
        {
            "field": "audio_fallback_reason",
            "value": cfg.get("_runtime_audio_fallback_reason", ""),
        },
        {"field": "runtime_config_path", "value": config_path},
        {
            "field": "audio_backend",
            "value": cfg.get(
                "_runtime_audio_backend", cfg.get("audio", {}).get("library", "")
            ),
        },
        {"field": "warmup_enabled", "value": int(final_cfg.get("warmup_enabled", True))},
        {"field": "motor_warmup_trials_per_block", "value": final_warmup_count("motor", cfg)},
        {"field": "cognitive_warmup_trials_per_block", "value": FINAL_WARMUP_TRIALS},
        {"field": "warmup_raw_path", "value": str(warmup_logger.path) if warmup_logger else ""},
        {"field": "warmup_event_path", "value": str(warmup_event_logger.path) if warmup_event_logger else ""},
        {"field": "screen_refresh_hz", "value": refresh_hz or ""},
        {"field": "screen_refresh_source", "value": cfg.get("_runtime_refresh_source", "")},
        {"field": "response_reader", "value": cfg.get("_runtime_response_reader", "off")},
        {"field": "eeg_trigger_enabled", "value": int(eeg_trigger.enabled)},
        {"field": "eeg_trigger_connected", "value": int(eeg_connected_at_end)},
        {"field": "eeg_trigger_sent_count", "value": eeg_trigger.sent_count},
        {"field": "eeg_trigger_failure_count", "value": eeg_trigger.failure_count},
        {"field": "eeg_trigger_last_error", "value": eeg_trigger.last_error or ""},
        {
            "field": "eeg_trigger_max_send_ms",
            "value": round(eeg_trigger.max_send_ms, 3),
        },
        {
            "field": "completion_status",
            "value": "error" if run_error else "complete" if completed else "partial",
        },
        {"field": "run_error", "value": str(run_error) if run_error else ""},
        {"field": "duration_s", "value": round(time.time() - run_started, 3)},
        {"field": "end_time", "value": time.strftime("%Y-%m-%d %H:%M:%S")},
    ]
    for field, value in context.items():
        if field not in {"phase", "is_warmup"}:
            info_rows.append({"field": field, "value": value})
    for name, export in csv_exports.items():
        info_rows.extend([
            {"field": f"rows_expected.{name}", "value": export.attempted},
            {"field": f"rows_saved.{name}", "value": saved_counts[name]},
        ])
    for field, value in {
        "target_letter": final_cfg["target_letter"],
        "cognitive_stimulus_duration_ms": float(final_cfg["stim_duration_s"]) * 1000,
        "visual_mask_kind": VISUAL_MASK_KIND if final_cfg["visual_mask_duration_s"] > 0 else "",
        "visual_mask_requested_ms": float(final_cfg["visual_mask_duration_s"]) * 1000,
        "fixation_duration_ms": float(final_cfg["fixation_duration_s"]) * 1000,
        "blank_min_ms": float(final_cfg["gap_min_s"]) * 1000,
        "blank_max_ms": float(final_cfg["gap_max_s"]) * 1000,
        "minimum_valid_rt_ms": float(final_cfg["minimum_valid_rt_s"]) * 1000,
    }.items():
        info_rows.append({"field": field, "value": value})
    for block, state in motor_states.items():
        for key, value in state.items():
            suffix = "stop_reason" if key == "reason" else key
            info_rows.append({"field": f"{block}_{suffix}", "value": value})
    completed = dict.fromkeys(FINAL_BLOCKS, 0)
    for row in all_rows:
        completed[row["block"]] += 1
    info_rows.extend({"field": f"completed_trials.{block}", "value": count}
                     for block, count in completed.items())
    metadata_path = raw_dir / f"{run_base}-session.json"
    summary_path = summary_dir / f"{run_base}-summary.xlsx"
    artifacts = {"raw": logger.path, "events": event_logger.path,
                 "warmup_raw": warmup_logger.path if warmup_logger else None,
                 "warmup_events": warmup_event_logger.path if warmup_event_logger else None}

    def save_metadata():
        write_final_session_metadata(
            path=metadata_path, cfg=cfg, context=context, info_rows=info_rows,
            motor_states=motor_states, artifacts=artifacts,
        )

    def record_storage_error(message):
        storage_errors.append(message)
        for item in info_rows:
            if item["field"] == "storage_status":
                item["value"] = "error"
            elif item["field"] == "storage_errors":
                item["value"] = " | ".join(storage_errors)

    try:
        save_metadata()
    except OSError as exc:
        record_storage_error(f"session metadata: {exc}")
    try:
        write_summary_report_workbook(
            raw_csv_path=logger.path,
            info_rows=info_rows,
            out_xlsx_path=summary_path,
            event_csv_path=event_logger.path,
            warmup_csv_path=warmup_logger.path if warmup_logger else None,
            saved_rows=all_rows,
            saved_warmup_rows=warmup_rows,
        )
    except Exception as exc:
        record_storage_error(f"summary workbook: {exc}")
        try:
            save_metadata()
        except OSError:
            pass
        summary_path = None
    if run_error is not None:
        raise RuntimeError(f"Final protocol stopped: {run_error}") from run_error
    return {
        "completed": completed,
        "raw_path": logger.path,
        "event_path": event_logger.path,
        "summary_path": summary_path,
        "session_metadata_path": metadata_path,
        "warmup_path": warmup_logger.path if warmup_logger else None,
        "warmup_event_path": warmup_event_logger.path if warmup_event_logger else None,
        "motor_state": motor_states["motor"],
        "motor_nontarget_state": motor_states["motor_nontarget"],
        "motor_states": motor_states,
    }

from __future__ import annotations

import sys
import math
from pathlib import Path

# Ensure imports work when running via PsychoPy Runner/Coder
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from psychopy import core, prefs, visual
from psychopy.hardware import keyboard

from experiment.core.config_loader import load_config
from experiment.core.i18n_loader import load_strings
from experiment.core.utils import resolve_runtime_path
from experiment.ui.screens import (
    INSTRUCTION_FONT, show_start_menu, show_run_plan_confirmation,
)
from experiment.core.run_plan import build_resolved_run_plan, format_run_plan


def _normalize_audio_latency_mode(value) -> str:
    """Return a valid PsychoPy 2022 audio latency-mode preference."""
    aliases = {
        "relaxed": 1,
        "high": 1,
        "balanced": 2,
        "medium": 2,
        "low": 3,
        "aggressive": 4,
        "very_low": 4,
    }

    if value is None or str(value).strip() == "":
        return "3"

    normalized = str(value).strip().lower()
    try:
        mode = int(normalized)
    except ValueError:
        if normalized not in aliases:
            print(
                f"WARN: invalid audio latency mode {value!r}; "
                "using PsychoPy default mode 3."
            )
            return "3"
        mode = aliases[normalized]

    if not 0 <= mode <= 4:
        print(
            f"WARN: audio latency mode {mode!r} is outside 0-4; "
            "using PsychoPy default mode 3."
        )
        return "3"
    return str(mode)


def main() -> None:
    user_cfg_path = resolve_runtime_path("config/config_user.yaml")
    user_cfg = Path(user_cfg_path)
    if not user_cfg.exists():
        raise FileNotFoundError(
            f"Required configuration file is missing: {user_cfg.as_posix()}"
        )
    cfg = load_config(user_cfg_path).raw
    runtime_config_path = str(user_cfg.resolve())
    print(f"Runtime configuration: {runtime_config_path}")
    print(f"Protocol: {cfg['protocol']}")
    print(f"Task version: {cfg['app']['version']}")
    audio_cfg = cfg["audio"]
    audio_lib = audio_cfg["library"]
    prefs.hardware["audioLib"] = [audio_lib]
    prefs.hardware["audioLatencyMode"] = _normalize_audio_latency_mode(
        audio_cfg.get("latency_mode")
    )
    try:
        from psychopy import sound
    except Exception as exc:
        raise RuntimeError(
            "PsychoPy's audio module could not be imported. Check the "
            "PsychoPy installation and its audio dependencies."
        ) from exc
    from experiment.core.final_audio_backend import select_final_audio_backend
    from experiment.core.fixed_audio_bank import FixedAudioBank

    probe_wav_path = FixedAudioBank(cfg).prepare_letter(
        letter=cfg["final_protocol"]["target_letter"],
        ear="both",
        duration_s=float(cfg["final_protocol"]["stim_duration_s"]),
    )
    selected_backend = select_final_audio_backend(
        sound, prefs, library=audio_lib, probe_wav_path=probe_wav_path,
        sample_rate_hz=int(audio_cfg.get("sample_rate_hz", 48_000)),
    )
    cfg["_runtime_audio_backend"] = selected_backend
    print(f"Audio backend: {selected_backend} (WAV loaded)")

    def build_window(current_cfg: dict) -> visual.Window:
        d = current_cfg.get("display", {})
        return visual.Window(
            size=(1280, 720),
            fullscr=bool(d.get("fullscreen", False)),
            screen=int(d.get("screen", 0)),
            units="norm",
            color=d.get("bg_color", "black"),
            waitBlanking=True,
            checkTiming=False,
        )

    def window_refresh_hz(window: visual.Window) -> float:
        refresh = None
        try:
            refresh = window.getActualFrameRate(
                nIdentical=20, nMaxFrames=240, threshold=1
            )
        except Exception:
            refresh = None
        if refresh is not None and math.isfinite(float(refresh)) and float(refresh) > 0:
            refresh = float(refresh)
            cfg["_runtime_refresh_source"] = "measured"
        else:
            configured = cfg.get("display", {}).get("refresh_hz", 60.0)
            try:
                refresh = float(configured)
            except (TypeError, ValueError):
                refresh = 60.0
            if not math.isfinite(refresh) or refresh <= 0:
                refresh = 60.0
            cfg["_runtime_refresh_source"] = "configured_fallback"
            print(
                "WARN: measured display refresh rate is unavailable. "
                f"Continuing at a fallback estimate of {refresh:.3f} Hz."
            )
        window.monitorFramePeriod = 1 / refresh
        window.refreshThreshold = 1.5 / refresh
        return refresh

    win = build_window(cfg)

    kb = keyboard.Keyboard()

    def confirm_current_plan() -> str:
        resolved = build_resolved_run_plan(cfg)
        lang = str(cfg["app"]["language"])
        audio_notice = ""
        if cfg.get("_runtime_audio_backend") == "sounddevice":
            audio_notice = load_strings(lang).get("final_audio_fallback_notice") + "\n\n"
        return show_run_plan_confirmation(
            win=win,
            kb=kb,
            plan_text=(
                (
                    f"Config: {runtime_config_path}\n"
                    f"Task version: {cfg['app']['version']}\n\n"
                )
                + audio_notice + format_run_plan(resolved, lang=lang)
            ),
            lang=lang,
            font=INSTRUCTION_FONT,
            text_color=cfg.get("display", {}).get("text_color", "white"),
            continue_key=cfg["keys"]["ui_continue"],
            quit_key=cfg["keys"]["ui_quit"],
        )

    participant_id = None
    pending_selection = None
    while True:
        plan_already_confirmed = False
        selection = pending_selection
        pending_selection = None
        if selection is None:
            selection = show_start_menu(
                win=win,
                kb=kb,
                lang=str(cfg.get("app", {}).get("language", "en")),
                font=cfg.get("display", {}).get("font"),
                text_color=cfg.get("display", {}).get("text_color", "white"),
                quit_key=cfg["keys"]["ui_quit"],
            )
        if selection is None:
            win.close()
            core.quit()
            return

        if selection == "settings":
            from experiment.ui.settings import save_user_settings, show_settings_dialog
            win.close()
            new_cfg = show_settings_dialog(cfg)
            if new_cfg is None:
                win = build_window(cfg)
                continue
            cfg = new_cfg
            save_user_settings(cfg, user_cfg_path)
            win = build_window(cfg)
            plan_choice = confirm_current_plan()
            if plan_choice == "settings":
                pending_selection = "settings"
                continue
            if plan_choice == "cancel":
                continue
            selection = "run"
            plan_already_confirmed = True

        if selection == "run":
            from experiment.ui.participant import show_participant_dialog
            if not plan_already_confirmed:
                plan_choice = confirm_current_plan()
                if plan_choice == "settings":
                    pending_selection = "settings"
                    continue
                if plan_choice == "cancel":
                    continue
            win.close()
            participant_id = show_participant_dialog(cfg)
            if participant_id is None:
                win = build_window(cfg)
                continue
            win = build_window(cfg)
            break

    from psychopy import logging
    from experiment.final_protocol import run_final_protocol
    # Same clock conversion as Window.getFutureFlipTime(clock="ptb").
    cfg["_runtime_flip_epoch_s"] = logging.defaultClock.getLastResetTime()
    try:
        run_final_protocol(
            cfg=cfg,
            win=win,
            kb=kb,
            participant_id=participant_id or "unknown",
            refresh_hz=window_refresh_hz(win),
            config_path=runtime_config_path,
        )
    finally:
        try:
            win.close()
        except Exception:
            pass
    core.quit()


if __name__ == "__main__":
    main()

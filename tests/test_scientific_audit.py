"""Scientific/measurement invariants of the existing task; no protocol changes."""

from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import unittest
import threading
from unittest.mock import patch
import wave

import numpy as np

from test_final_updates import Window, config
from test_final_exports import load_protocol_functions, protocol_runner
from experiment.core.eeg_trigger import EEGTrigger, TriggerRecord
from experiment.core.event_rows import response_event_rows, trigger_event_rows
from experiment.core.final_scoring import audio_flip_diagnostic, score_final_trial
from experiment.core.final_trial_runtime import FinalTrialRuntime
from experiment.core.fixed_audio_bank import FixedAudioBank
from experiment.core.trial_generator import generate_final_baseline, generate_final_bimodal, generate_final_cross_modal, generate_final_motor
from experiment.core.types import KeyPress, Response
from experiment.core.visual_mask import VISUAL_MASK_KIND, static_noise_image


ROOT = Path(__file__).resolve().parents[1]


class TimedKeyboard:
    """Global key-down times and delivery times survive keyboard clock resets."""
    def __init__(self, win, sequences):
        self.win, self.sequences = win, list(sequences)
        self.pending, self.epoch = [], 0
        self.clock = SimpleNamespace(reset=self.reset, getTime=lambda: win.time - self.epoch)

    def reset(self):
        self.epoch = self.win.time
        if self.sequences:
            for down, delivery, key in self.sequences.pop(0):
                self.pending.append((self.epoch + down, self.epoch + delivery, key))

    def getKeys(self, **kwargs):
        due = [p for p in self.pending if p[1] <= self.win.time + 1e-9]
        self.pending = [p for p in self.pending if p not in due]
        return [SimpleNamespace(name=key, rt=down-self.epoch) for down, _, key in due]


class ScientificAuditTests(unittest.TestCase):
    def test_fullscreen_masks_and_stage_writes_on_normal_completion_and_quit(self):
        for scenario in ("normal", "quit", "late_mask_flip"):
            with self.subTest(scenario=scenario):
                cfg = config()
                win = Window(60)
                win.frameIntervals = []
                flip = win.flip
                quit_during_second_trial = scenario == "quit"

                def record_flip():
                    interval = 1/60
                    if scenario == "late_mask_flip" and win.frames.count("mask") == 1 and win.frames[-1] == "mask":
                        win.time += 1/60
                        interval += 1/60
                    flip()
                    if win.recordFrameIntervals:
                        win.frameIntervals.append(interval)

                win.flip = record_flip
                win.clearBuffer = lambda: setattr(win, "drawn", None)
                second_keys = [(.05, .05, "q")] if quit_during_second_trial else []
                kb = TimedKeyboard(win, [[], second_keys])
                kb.clearEvents = lambda: None
                draws = []

                def draw(name):
                    return lambda: setattr(win, "drawn", name)

                def image_stim(**kwargs):
                    draws.append(kwargs)
                    return SimpleNamespace(draw=draw("mask"))

                stimuli = SimpleNamespace(letters={letter: SimpleNamespace(draw=draw("letter"))
                                                    for letter in cfg["stimuli"]["letters"]},
                                          fixation_stim=SimpleNamespace(draw=draw("fixation")))
                runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg)
                protocol = load_protocol_functions({
                    "_run_trials", "_preload_visual_masks", "_decorate_timing",
                    "_frame_stats", "_write_trial_events", "_final_trigger_code", "_stimulus_trigger_callback",
                }, visual=SimpleNamespace(ImageStim=image_stim), static_noise_image=static_noise_image,
                    core=SimpleNamespace(getTime=runtime.now), _score_trial=score_final_trial,
                    trigger_event_rows=trigger_event_rows,
                    _runtime_cache=lambda **kwargs: (stimuli, runtime), _show_instruction=lambda **kwargs: None)
                trials = generate_final_baseline(2, 1, modality="visual")
                protocol["_decorate_timing"](trials, cfg=cfg, seed=2, refresh_hz=60)
                rows, events = [], []

                def write_row(row):
                    self.assertFalse(win.recordFrameIntervals)
                    rows.append(row)

                def write_rows(batch):
                    self.assertFalse(win.recordFrameIntervals)
                    events.extend(batch)

                # Exercise the actual serial send order with a fake open port.
                eeg = EEGTrigger()
                eeg.enabled = True
                sent = []

                def write_serial(data):
                    self.assertTrue(win.recordFrameIntervals)
                    sent.append(data)
                    return len(data)

                eeg.ser = SimpleNamespace(is_open=True, write=write_serial)
                run = protocol["_run_trials"]
                kwargs = dict(trials=trials, cfg=cfg, win=win, kb=kb, strings=None, factory=None,
                              cache={}, instruction_key="", eeg_trigger=eeg,
                              logger=SimpleNamespace(write_row=write_row),
                              event_logger=SimpleNamespace(write_rows=write_rows))
                if quit_during_second_trial:
                    with self.assertRaises(KeyboardInterrupt):
                        run(**kwargs)
                else:
                    run(**kwargs)
                self.assertEqual(len(draws), 2)
                for image in draws:
                    self.assertEqual((image["units"], image["size"], image["pos"]),
                                     ("norm", (2.0, 2.0), (0.0, 0.0)))
                    self.assertEqual(image["image"].shape, (64, 64))
                    self.assertFalse(image["interpolate"])
                self.assertEqual(len(rows), 1 if quit_during_second_trial else 2)
                self.assertEqual(win.frames.count("mask"), len(rows))
                self.assertTrue(all(row["visual_mask_kind"] == VISUAL_MASK_KIND for row in rows))
                expected_mask_ms = [16.667] * len(rows)
                expected_long_frames = [0] * len(rows)
                if scenario == "late_mask_flip":
                    expected_mask_ms[0], expected_long_frames[0] = 33.333, 1
                self.assertEqual([row["actual_visual_mask_duration_ms"] for row in rows], expected_mask_ms)
                self.assertEqual([row["long_frame_count"] for row in rows], expected_long_frames)
                markers = [event for event in events if event["event_type"] == "eeg_trigger"]
                self.assertEqual([event["eeg_marker_sequence"] for event in markers], [1, 2])
                self.assertEqual(sent, [bytes((int(event["key"]), 0)) for event in markers])
                self.assertEqual(markers[-1]["eeg_epoch_status"],
                                 "unscored" if quit_during_second_trial else "included")

    def test_eeg_requires_ptb_and_behavioral_sounddevice_is_explicit(self):
        from experiment.core.config_loader import _validate_and_prepare
        cfg = config()
        cfg["audio"]["library"] = "sounddevice"
        with self.assertRaisesRegex(ValueError, "requires"):
            _validate_and_prepare(cfg)
        cfg["eeg"]["enabled"] = False
        _validate_and_prepare(cfg)
        self.assertEqual(cfg["audio"]["library"], "sounddevice")

    def test_failed_ptb_probe_never_opens_sounddevice(self):
        from experiment.core import final_audio_backend as backend
        original = object()
        sound = SimpleNamespace(Sound=original)
        with patch.object(backend, "_load_direct_ptb_class", side_effect=ImportError("PTB")), \
             patch.object(backend, "_load_direct_sounddevice_class") as alternate:
            with self.assertRaisesRegex(RuntimeError, "No automatic fallback"):
                backend.select_final_audio_backend(sound, SimpleNamespace(hardware={}),
                    library="ptb", probe_wav_path=ROOT / "stimuli/audio_bank/routed/B/B_500000us_both.wav")
            alternate.assert_not_called()
            self.assertIs(sound.Sound, original)

    def test_audio_preload_pairs_each_sound_with_its_actual_duration_once(self):
        preload = load_protocol_functions({"_preload_audio"})["_preload_audio"]
        bank = FixedAudioBank(config())
        loaded = []
        def load(letter, duration):
            loaded.append(letter)
            path = bank.prepare_letter(letter=letter, ear="both", duration_s=duration)
            return path, bank.source_active_duration_s(path)
        for duration in (.3, .5):
            loaded.clear()
            cache = preload(SimpleNamespace(load_letter=load), ["B", "A", " b "], duration)
            self.assertEqual(loaded, ["A", "B"])
            for letter, (path, actual) in cache.items():
                self.assertEqual(path.parent.name, letter)
                self.assertEqual(actual, .5 if duration == .5 else {"A": 11268, "B": 11754}[letter]/48000)

    def test_playback_variants_have_no_leading_zero_frame(self):
        bank = FixedAudioBank(config())
        for letter in config()["stimuli"]["letters"]:
            for duration in (.3, .5):
                path = bank.prepare_letter(letter=letter, ear="both", duration_s=duration)
                with wave.open(str(path)) as wav:
                    self.assertTrue(np.all(np.frombuffer(wav.readframes(1), dtype="<i2") != 0), path)

    def test_flip_timing_checks_use_ptb_epoch_and_detect_missed_frame(self):
        for missed in (0, 1):
            cfg = config()
            cfg.update(_runtime_audio_backend="ptb", _runtime_flip_epoch_s=1000.)
            win = Window(60)
            regular = win.flip
            def flip():
                win.time += missed / 60
                regular()
                return win.time
            win.flip = flip
            runtime = FinalTrialRuntime(win=win, kb=TimedKeyboard(win, [[]]),
                                        now=lambda: win.time, cfg=cfg)
            trial = generate_final_cross_modal(1, 1)[0]
            trial.meta["audio_scheduled_ptb_s"] = 1000 + 1/60
            runtime.onset(trial, Response(), None, sound=object())
            trial.meta["audio_timing_mode"] = "scheduled_ptb"
            delta, status = audio_flip_diagnostic(trial.meta, cfg)
            self.assertEqual(delta, round(missed * 1000/60, 3))
            self.assertEqual(status, "review" if missed else "within_half_frame")

    def test_only_first_in_window_arrow_gets_marker_including_choice_errors(self):
        for motor in (False, True):
            for presses, expected in (
                ([], []), ([(.2, "space")], []),
                ([(-.01, "right")], []),
                ([(.099, "left"), (.2, "left")], []),
                ([(.1, "left"), (.1, "left"), (.25, "right")], [60]),
                ([(.25, "right"), (.4, "left")], [61]),
                ([(.9, "left"), (.3, "right")], [61]),
                ([(1.999, "right")], [61]), ([(2., "left")], []),
                ([(2.01, "right")], []),
            ):
                with self.subTest(motor=motor, presses=presses):
                    cfg, win, sent = config(), Window(60), []
                    kb = TimedKeyboard(win, [])
                    eeg = EEGTrigger()
                    eeg.enabled = True
                    eeg.ser = SimpleNamespace(is_open=True, write=lambda b: sent.append(b) or len(b))
                    runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg, eeg_trigger=eeg)
                    trial = generate_final_motor(1, 1)[0] if motor else generate_final_bimodal(3, 5)[0]
                    trial.meta.update(stim_duration_s=.5, response_deadline_s=2., minimum_valid_rt_s=.1)
                    resp = Response(stim_onset_mono_s=0., window_duration_s=2.)
                    kb.pending = [(t, t, key) for t, key in presses]
                    win.time = 3.
                    runtime.poll(resp, motor=motor)
                    row = score_final_trial(trial, resp, cfg=cfg)
                    self.assertEqual(row["timing_class"] == "valid", bool(expected))
                    self.assertEqual(sent, [bytes([code, 0]) for code in expected])

    def test_worker_sends_without_another_frame_and_stops_cleanly(self):
        cfg, win = config(), Window(60)
        kb = TimedKeyboard(win, [])
        kb.getBackend = lambda: "ptb"
        sent = []
        arrived = threading.Event()
        def write(data):
            sent.append(data)
            arrived.set()
            return len(data)
        eeg = EEGTrigger()
        eeg.enabled = True
        eeg.ser = SimpleNamespace(is_open=True, write=write)
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg, eeg_trigger=eeg)
        trial = generate_final_bimodal(3, 5)[0]
        trial.meta.update(foreperiod_seed=2, stim_duration_s=.5, visual_mask_duration_s=0)
        runtime.start_reader()
        thread = runtime._reader
        try:
            resp = runtime.cognitive(trial, lambda: None, None, None)
            # No display flip or foreground poll occurs during this wait.
            kb.pending = [(resp.stim_onset_mono_s + .25, win.time, "right")]
            self.assertTrue(arrived.wait(2))
            runtime.poll(resp)
            self.assertEqual(sent, [bytes((61, 0))])
            self.assertAlmostEqual(resp.keys[0].rt_s, .25)
        finally:
            runtime.stop_reader()
        self.assertFalse(thread.is_alive())

    def test_worker_read_crossing_onset_and_main_thread_only_driver(self):
        for failure in (False, True):
            cfg, win, sent = config(), Window(60), []
            entered, release = threading.Event(), threading.Event()
            kb = TimedKeyboard(win, [])
            kb.getBackend = lambda: "ptb"
            def read(**kwargs):
                if threading.current_thread() is threading.main_thread():
                    return [SimpleNamespace(name="left", rt=1.25)]
                entered.set()
                if not release.wait(2) or failure:
                    raise RuntimeError("Driver requires main thread")
                return [SimpleNamespace(name="right", rt=.8)]
            kb.getKeys = read
            eeg = EEGTrigger()
            eeg.enabled = True
            eeg.ser = SimpleNamespace(is_open=True, write=lambda b: sent.append(b) or len(b))
            runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg, eeg_trigger=eeg)
            prior, current = Response(stim_onset_mono_s=0.), Response()
            runtime.start_reader()
            try:
                runtime._window = (prior, None, False)
                self.assertTrue(entered.wait(2))
                win.time = 1 - 1/60
                runtime.onset(generate_final_bimodal(3, 5)[0], current, None)
                release.set()
                win.time = 1.3
                runtime.poll(current, previous=prior)
                self.assertEqual([k.key for k in current.keys], ["left"])
                self.assertEqual([k.key for k in prior.keys], [] if failure else ["right"])
                self.assertEqual(sent, [bytes((60, 0))] if failure else [bytes((61, 0)), bytes((60, 0))])
                self.assertEqual(cfg["_runtime_response_reader"], "frame_fallback" if failure else "ptb_worker")
            finally:
                release.set()
                runtime.stop_reader()

    def test_preparation_warning_and_carryover_marker_ownership(self):
        cfg, win, sent = config(), Window(60), []
        kb = TimedKeyboard(win, [])
        eeg = EEGTrigger()
        eeg.enabled = True
        eeg.ser = SimpleNamespace(is_open=True, write=lambda b: sent.append(b) or len(b))
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg, eeg_trigger=eeg)
        win.time = 3.
        resp = Response(stim_onset_mono_s=2.)
        kb.pending = [(2.3, 2.3, "left")]
        self.assertTrue(runtime.poll(resp, motor=True, pre=True))
        self.assertFalse(sent)
        previous = Response(stim_onset_mono_s=1.)
        kb.pending = [(1.9, 2.1, "right")]
        runtime.poll(resp, previous=previous)
        self.assertEqual(sent, [bytes((61, 0))])
        self.assertEqual(previous.events[-1].event_type, "eeg_response_trigger")
        self.assertFalse(resp.keys)

    def test_incomplete_timing_diagnostics_do_not_interrupt_scoring(self):
        cfg = config()
        cfg["_runtime_flip_epoch_s"] = 1000.
        trial = generate_final_bimodal(3, 5)[0]
        trial.meta.update(stim_duration_s=.5, response_deadline_s=2., minimum_valid_rt_s=.1,
                          audio_timing_mode="scheduled_ptb", audio_scheduled_ptb_s=1000.)
        for stamp in (None, "", float("nan"), float("inf"), object()):
            trial.meta["_audio_flip_time"] = stamp
            row = score_final_trial(trial, Response(), cfg=cfg)
            self.assertEqual(row["audio_flip_status"], "unavailable")
            self.assertEqual(row["audio_flip_delta_ms"], "")

    def test_marker_delay_keeps_original_rt(self):
        win = Window(60)
        kb = TimedKeyboard(win, [[(.201, .215, "left")]])
        eeg = EEGTrigger()
        eeg.enabled = True
        eeg.ser = SimpleNamespace(is_open=True, write=len)
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=config(), eeg_trigger=eeg)
        trial = generate_final_cross_modal(1, 1)[0]
        resp = Response()
        runtime.onset(trial, resp, None)
        win.time += .217
        runtime.poll(resp)
        self.assertAlmostEqual(resp.keys[0].rt_s, .201)
        events = response_event_rows(trial=trial, resp=resp)
        self.assertEqual(events[-1]["response_dispatch_delay_ms"], 16.)

    def test_sounddevice_start_runs_after_the_flip_trigger(self):
        cfg = config()
        cfg["_runtime_audio_backend"] = "sounddevice"
        win = Window(60)
        runtime = FinalTrialRuntime(win=win, kb=TimedKeyboard(win, [[]]),
                                    now=lambda: win.time, cfg=cfg)
        trial = generate_final_cross_modal(1, 1)[0]
        response = Response()
        requests = []
        sound = SimpleNamespace(play=lambda: requests.append(("audio", win.time)))

        def trigger():
            requests.append(("eeg", response.stim_onset_mono_s))

        runtime.onset(trial, response, None, sound=sound, callback=trigger)
        self.assertEqual(requests, [("eeg", 1/60), ("audio", 1/60)])

    def test_disconnected_eeg_send_failure_is_reported_once(self):
        eeg = EEGTrigger()
        eeg.enabled = True
        eeg.ser = SimpleNamespace(is_open=False)
        self.assertIsNone(eeg.send(20))
        self.assertIsNone(eeg.send(21))
        self.assertEqual(eeg.failure_count, 1)
        self.assertIn("closed", eeg.last_error)

    def test_event_wall_time_formatting_uses_the_captured_time(self):
        cfg = config()
        win = Window(60)
        runtime = FinalTrialRuntime(win=win, kb=TimedKeyboard(win, [[]]),
                                    now=lambda: win.time, cfg=cfg)
        response = Response()
        wall = 1_800_000_000.12345
        with patch("experiment.core.final_trial_runtime.time.time", return_value=wall):
            runtime.event(response, "stim_onset")
        trial = generate_final_motor(1, 1)[0]
        rows = response_event_rows(trial=trial, resp=response)
        self.assertEqual(rows[0]["event_datetime"],
                         datetime.fromtimestamp(wall).isoformat(timespec="milliseconds").split("T")[1])
        self.assertEqual(rows[0]["event_mono_s"], win.time)

    def test_scoring_correct_and_wrong_responses_for_every_current_condition(self):
        cfg = config()
        trials = [*generate_final_motor(2, 1), *generate_final_motor(2, 1, non_target=True),
                  *generate_final_baseline(20, 1, modality="visual"),
                  *generate_final_baseline(20, 1, modality="audio"),
                  *generate_final_bimodal(60, 1), *generate_final_cross_modal(60, 1)]
        for trial in trials:
            trial.meta.update(stim_duration_s=.5, response_deadline_s=2, minimum_valid_rt_s=.1)
            expected = trial.meta["expected_response_keys"]
            good = Response(keys=[KeyPress(k, .25) for k in expected])
            self.assertEqual(score_final_trial(trial, good, cfg=cfg)["correct"], 1)
            wrong_key = "right" if expected == ["left"] else "left"
            wrong = Response(keys=[KeyPress(wrong_key, .25)])
            self.assertEqual(score_final_trial(trial, wrong, cfg=cfg)["correct"], 0)

    def test_early_late_and_missing_first_press_are_invalid(self):
        cfg = config()
        trial = generate_final_motor(1, 1)[0]
        trial.meta.update(stim_duration_s=.5, response_deadline_s=2, minimum_valid_rt_s=.1)
        for keys, error in (
            ([KeyPress("left", .099), KeyPress("left", .25)], "early"),
            ([KeyPress("left", 2.01)], "late"),
            ([], "omission"),
        ):
            self.assertEqual(score_final_trial(trial, Response(keys=keys), cfg=cfg)["error_type"], error)

    def test_second_press_does_not_change_cognitive_accuracy_or_rt(self):
        cfg = config()
        trial = next(t for t in generate_final_baseline(5, 1, modality="visual") if t.expect_enter)
        trial.meta.update(stim_duration_s=.5, response_deadline_s=2, minimum_valid_rt_s=.1)
        for key, correct in (("left", 1), ("right", 0)):
            presses = [KeyPress(key, .25), KeyPress("left", .3)]
            row = score_final_trial(trial, Response(keys=presses), cfg=cfg)
            self.assertEqual(row["correct"], correct)
            self.assertEqual(row["response_keys"], key)
            self.assertEqual(row["rt_ms"], 250)

    def test_blank_foreperiod_responses_belong_to_previous_trial(self):
        self.check_carryover((.8, .8, "left"), .8)

    def test_pre_onset_key_delivered_after_next_onset_keeps_previous_owner(self):
        # 0.5s exposure + 1 mask frame + .25s fixation + .7s blank = 1.4667s.
        self.check_carryover((1.45, 1.47, "left"), 1.45)

    def check_carryover(self, first_press, expected_rt):
        cfg = config()
        cfg["final_protocol"].update(gap_min_s=.7, gap_max_s=.7)
        win = Window(60)
        kb = TimedKeyboard(win, [[first_press], [(.2, .2, "left")]])
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg)
        trials = generate_final_motor(2, 1)
        for trial in trials:
            trial.meta.update(foreperiod_seed=4, stim_duration_s=.5,
                              visual_mask_duration_s=.01, response_deadline_s=2, minimum_valid_rt_s=.1)
        first = runtime.cognitive(trials[0], lambda: None, lambda: None, lambda: None)
        second = runtime.cognitive(trials[1], lambda: None, lambda: None, lambda: None, previous=first)
        runtime.finish(trials[1], second, lambda: None)
        self.assertEqual(len(first.keys), 1)
        self.assertAlmostEqual(first.keys[0].rt_s, expected_rt)
        self.assertEqual(len(second.keys), 1)
        self.assertAlmostEqual(second.keys[0].rt_s, .2)

    def test_ptb_audio_is_prescheduled_in_ptb_timebase(self):
        cfg = config()
        cfg["_runtime_audio_backend"] = "ptb"
        win = Window(60)
        regular_flip = win.flip

        def drop_early_blank_frame():
            if len(win.frames) == 20:
                win.time += 1 / 60
            regular_flip()

        win.flip = drop_early_blank_frame
        win.getFutureFlipTime = lambda clock=None: win.time + 1/60 + (1000 if clock == "ptb" else 0)
        kb = TimedKeyboard(win, [[]])
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg)
        scheduled = []
        sound = SimpleNamespace(play=lambda **kw: scheduled.append((win.time, kw["when"])))
        trial = generate_final_cross_modal(1, 1)[0]
        trial.meta.update(foreperiod_seed=4, stim_duration_s=.5, visual_mask_duration_s=0,
                          audio_file_duration_s=.5)
        response = runtime.cognitive(
            trial, lambda: None, lambda: setattr(win, "drawn", "letter"), None, sound=sound,
        )
        self.assertEqual(len(scheduled), 1)
        requested_at, when = scheduled[0]
        self.assertLess(requested_at, response.stim_onset_mono_s)
        self.assertAlmostEqual(when-1000, response.stim_onset_mono_s)
        self.assertAlmostEqual(response.stim_onset_mono_s - trial.meta["planned_stim_onset_mono_s"], 1/60)

    def test_all_stimulus_conditions_have_expected_eeg_codes(self):
        cfg = config()
        code = protocol_runner().__globals__["_final_trigger_code"]
        self.assertEqual(code(generate_final_motor(1, 1)[0], cfg), 10)
        self.assertEqual(code(generate_final_motor(1, 1, non_target=True)[0], cfg), 11)
        bi = generate_final_bimodal(300, 1)
        self.assertEqual({code(t, cfg) for t in bi}, {40, 41, 42, 43})
        for trial in bi:
            expected = (40 if trial.visual_present else 42) + int(not trial.meta["target_present"])
            self.assertEqual(code(trial, cfg), expected)
        self.assertEqual({code(t, cfg) for t in generate_final_cross_modal(60, 1)}, {50, 51, 52, 53})

    def test_duplicate_key_report_does_not_send_duplicate_eeg_marker(self):
        cfg = config()
        win = Window(60)
        key = SimpleNamespace(name="left", rt=.25)
        kb = SimpleNamespace(clock=SimpleNamespace(getTime=lambda: 0), getKeys=lambda **kwargs: [key])
        sent = []
        def send(code, mono_s, record):
            sent.append(code)
            return TriggerRecord(code, 0, mono_s, sequence=4)
        eeg = SimpleNamespace(send=send, last_error=None, fail_if_unavailable=True)
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg, eeg_trigger=eeg)
        response = Response(stim_onset_mono_s=0)
        runtime.poll(response)
        runtime.poll(response)
        self.assertEqual(sent, [60])
        self.assertEqual(len(response.keys), 1)
        marker = next(event for event in response.events if event.event_type == "eeg_response_trigger")
        self.assertEqual(marker.eeg_marker_sequence, 4)
        self.assertEqual(marker.wall_s, 0)

    def test_all_seven_configured_audio_files_exist_and_are_stereo_500ms(self):
        cfg = config()
        bank = FixedAudioBank(cfg)
        requested = cfg["final_protocol"]["stim_duration_s"]
        for letter in cfg["stimuli"]["letters"]:
            path = bank.prepare_letter(letter=letter, ear="both", duration_s=requested)
            with wave.open(str(path), "rb") as handle:
                self.assertEqual(handle.getframerate(), 48000)
                self.assertEqual(handle.getnchannels(), 2)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertEqual(handle.getnframes(), round(requested*48000))
                samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, 2)
            self.assertTrue(np.any(samples))
            np.testing.assert_array_equal(samples[:, 0], samples[:, 1])
            self.assertNotEqual(samples[0, 0], 0)
            early_pcm = samples[:480, 0].astype(float) / 32768
            # Every current letter has measurable energy in its first 10 ms.
            self.assertGreater(np.max(np.sqrt(np.mean(early_pcm.reshape(-1, 48)**2, axis=1))), .01)

    def test_configured_trial_counts_expose_sparse_shift_cost_cells(self):
        cfg = config()["final_protocol"]
        baseline = generate_final_baseline(cfg["baseline_trials"], 1, modality="visual",
                                           target_proportion=cfg["target_proportion"])
        self.assertEqual(sum(t.meta["target_present"] for t in baseline), 1)
        missing = 0
        for seed in range(1000):
            counts = Counter(t.meta["transition"] for t in generate_final_bimodal(
                cfg["bimodal_trials"], seed, target_proportion=cfg["target_proportion"])
                if t.meta["target_present"])
            missing += any(counts[key] == 0 for key in ("audio_to_visual", "visual_to_visual", "visual_to_audio", "audio_to_audio"))
        self.assertEqual(missing, 397)


if __name__ == "__main__":
    unittest.main()

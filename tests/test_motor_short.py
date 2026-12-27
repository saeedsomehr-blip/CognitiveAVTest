"""Motor trial completion and bounded short-sample calibration."""

from types import SimpleNamespace
import unittest

from test_final_updates import Window, config
from experiment.core.config_loader import _validate_and_prepare
from experiment.core.final_scoring import score_final_trial
from experiment.core.final_trial_runtime import FinalTrialRuntime
from experiment.core.motor_stability import motor_stop_factory
from experiment.core.trial_generator import generate_final_motor


class ScheduledKeyboard:
    def __init__(self, win, presses):
        self.win, self.presses = win, list(presses)
        self.epoch, self.active = 0, False
        self.clock = SimpleNamespace(reset=self.reset, getTime=lambda: win.time - self.epoch)

    def reset(self):
        self.epoch, self.active = self.win.time, True

    def getState(self, keys):
        return [False] * len(keys)

    def getKeys(self, **kwargs):
        due = []
        while self.active and self.presses and self.presses[0][0] <= self.win.time - self.epoch + 1e-9:
            rt, name = self.presses.pop(0)
            due.append(SimpleNamespace(name=name, rt=rt))
        return due


class ShortMotorTests(unittest.TestCase):
    def run_motor(self, presses, non_target=False):
        cfg = config()
        win = Window(60)
        kb = ScheduledKeyboard(win, presses)
        feedback = []
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg,
                                    motor_error_draw=lambda key: feedback.append((key, win.time)))
        trial = generate_final_motor(1, 1, non_target=non_target)[0]
        trial.meta.update(foreperiod_seed=123, minimum_valid_rt_s=.1,
                          stim_duration_s=2, response_deadline_s=2)
        response = runtime.motor(trial, lambda: None, lambda: setattr(win, "drawn", "letter"))
        return response, trial, cfg, feedback

    def test_wrong_key_does_not_remove_letter_or_rehabilitate_trial(self):
        response, trial, cfg, feedback = self.run_motor([(.2, "right"), (.5, "left")])
        duration = response.stim_offset_mono_s - response.stim_onset_mono_s
        self.assertGreaterEqual(duration, .5)
        self.assertLess(duration, .55)
        self.assertTrue(feedback)
        self.assertEqual({key for key, _ in feedback}, {"left"})
        self.assertEqual([key.key for key in response.keys], ["right"])
        self.assertTrue(any(event.event_type == "extra_keypress" and event.key == "left" for event in response.events))
        self.assertEqual(score_final_trial(trial, response, cfg=cfg)["correct"], 0)

    def test_wrong_key_only_stays_until_timeout(self):
        response, _, _, feedback = self.run_motor([(.2, "right")])
        self.assertGreaterEqual(response.stim_offset_mono_s - response.stim_onset_mono_s, 2)
        self.assertTrue(feedback)

    def test_correct_key_ends_trial_and_is_valid_for_each_finger(self):
        for non_target in (False, True):
            key = "right" if non_target else "left"
            response, trial, cfg, feedback = self.run_motor([(.25, key)], non_target)
            duration = response.stim_offset_mono_s - response.stim_onset_mono_s
            self.assertLess(duration, .3)
            self.assertFalse(feedback)
            self.assertEqual(score_final_trial(trial, response, cfg=cfg)["correct"], 1)

    def test_early_expected_press_does_not_end_or_become_valid(self):
        response, trial, cfg, _ = self.run_motor([(.05, "left"), (.3, "left")])
        self.assertGreaterEqual(response.stim_offset_mono_s - response.stim_onset_mono_s, .3)
        self.assertEqual(score_final_trial(trial, response, cfg=cfg)["error_type"], "early")

    def test_auditory_motor_cancels_queued_audio_on_premature_press(self):
        cfg, win = config(), Window(60)
        cfg["_runtime_audio_backend"] = "ptb"
        played, stopped = [], []
        sound = SimpleNamespace(play=lambda when: played.append((win.time, when)),
                                stop=lambda: stopped.append(win.time))
        kb = ScheduledKeyboard(win, [(.25, "right")])
        ordinary_keys = kb.getKeys
        premature_sent = False

        def get_keys(**kwargs):
            nonlocal premature_sent
            if played and not premature_sent and win.time > played[0][0]:
                premature_sent = True
                return [SimpleNamespace(name="right", tDown=win.time)]
            return ordinary_keys(**kwargs)

        kb.getKeys = get_keys
        runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg)
        trial = generate_final_motor(1, 1, modality="audio", non_target=True)[0]
        trial.meta.update(foreperiod_seed=123, stim_duration_s=.5, response_deadline_s=2,
                          minimum_valid_rt_s=.1, audio_file_duration_s=.5)
        response = runtime.motor(trial, lambda: None, None, sound=sound)
        self.assertEqual(len(played), 2)
        self.assertEqual(len(stopped), 2)
        self.assertLess(stopped[0], played[0][1])
        self.assertAlmostEqual(played[1][1], response.stim_onset_mono_s)
        self.assertAlmostEqual(stopped[1], response.stim_offset_mono_s)
        self.assertEqual(trial.meta["premature_restart_count"], 1)
        self.assertEqual(score_final_trial(trial, response, cfg=cfg)["correct"], 1)

    def test_stops_at_ten_valid_responses_and_excludes_practice(self):
        predicate, state = motor_stop_factory(config())
        good = dict(correct=1, expected_response="left", rt_ms=250)
        rows = [{**good, "is_warmup": 1} for _ in range(5)]
        for n in range(1, 11):
            rows.append(dict(good))
            self.assertEqual(predicate(rows[-1], rows), n == 10)
        self.assertEqual(state["valid_trials"], 10)
        self.assertEqual(state["reason"], "sample_complete")
        self.assertEqual(state["median_rt_ms"], 250)

    def test_stops_after_fifteen_failed_attempts(self):
        predicate, state = motor_stop_factory(config())
        wrong = dict(correct=0, expected_response="left", rt_ms=250)
        for n in range(1, 16):
            self.assertEqual(predicate(wrong, [wrong] * n), n == 15)
        self.assertEqual(state["reason"], "insufficient_valid_trials")
        self.assertNotIn("median_rt_ms", state)

    def test_old_configuration_migrates_without_stability_fields(self):
        cfg = config()
        cfg["final_protocol"]["motor"] = dict(minimum_valid_trials=20, max_valid_trials=80, max_attempts=120)
        _validate_and_prepare(cfg)
        motor = cfg["final_protocol"]["motor"]
        self.assertEqual(motor["valid_responses"], 10)
        self.assertEqual(motor["max_attempts"], 15)
        self.assertNotIn("stability_window", motor)
        self.assertNotIn("minimum_valid_trials", motor)


if __name__ == "__main__":
    unittest.main()

import copy
import json
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import yaml

from experiment.core.final_scoring import score_final_trial
from experiment.core.config_loader import _validate_and_prepare
from experiment.core.final_trial_runtime import FinalTrialRuntime
from experiment.core.final_warmup import generate_final_warmup, run_final_stage
from experiment.core.motor_stability import motor_stop_factory
from experiment.core.run_plan import build_resolved_run_plan
from experiment.core.trial_generator import generate_final_motor, generate_final_bimodal
from experiment.core.types import FINAL_PROTOCOL_REVISION, MOTOR_BLOCKS, KeyPress, Response
from experiment.core.visual_mask import static_noise_image


ROOT = Path(__file__).resolve().parents[1]


def config():
    return yaml.safe_load((ROOT / "config/config_user.yaml").read_text(encoding="utf-8"))


class Window:
    def __init__(self, hz):
        self.hz, self.time = hz, 0.0
        self.callbacks = []
        self.drawn = None
        self.frames = []

    def callOnFlip(self, callback, *args):
        self.callbacks.append((callback, args))

    def flip(self):
        self.time += 1 / self.hz
        self.frames.append(self.drawn)
        self.drawn = None
        callbacks, self.callbacks = self.callbacks, []
        for callback, args in callbacks:
            callback(*args)

    def getFutureFlipTime(self, clock=None):
        return self.time + 1 / self.hz


class FinalUpdatesTests(unittest.TestCase):
    def test_older_config_ignores_impossible_quota_and_updates_revision(self):
        cfg = config()
        cfg["final_protocol"]["transition_quota_each"] = 50000
        cfg["final_protocol"]["revision"] = "old_revision"
        cfg["app"]["version"] = "2.0.0-final"
        for block in MOTOR_BLOCKS[1:]:
            del cfg["eeg"]["codes"][block]
        _validate_and_prepare(cfg)
        self.assertEqual([cfg["eeg"]["codes"][b] for b in MOTOR_BLOCKS], [10, 11, 12, 13])
        self.assertEqual(cfg["app"]["version"], "8.0.0")
        self.assertNotIn("transition_quota_each", cfg["final_protocol"])
        self.assertNotIn("visual_mask_size_scale", cfg["final_protocol"])
        self.assertEqual(cfg["final_protocol"]["revision"], FINAL_PROTOCOL_REVISION)

    def test_settings_dialog_preserves_field_mapping_without_quota(self):
        class Dialog:
            def __init__(self, **kwargs):
                self.values = []
                self.OK = True

            def addField(self, label, initial, **kwargs):
                self.assert_no_quota(label)
                self.values.append(initial)

            @staticmethod
            def assert_no_quota(label):
                if "quota" in label.lower():
                    raise AssertionError(label)

            def show(self):
                return self.values

        spec = importlib.util.spec_from_file_location("settings_under_test", ROOT / "experiment/ui/final_settings.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict("sys.modules", {"psychopy": SimpleNamespace(gui=SimpleNamespace(Dlg=Dialog))}):
            spec.loader.exec_module(module)
            cfg = config()
            updated = module.show_final_protocol_settings(cfg)
        for key in ("minimum_valid_rt_s", "fixation_duration_s", "warmup_enabled",
                    "visual_mask_duration_s", "visual_mask_contrast", "visual_mask_grid", "bimodal_trials"):
            self.assertEqual(updated["final_protocol"][key], cfg["final_protocol"][key])

    def test_motor_letters_keys_and_scoring(self):
        cfg = config()
        for non_target in (False, True):
            trials = generate_final_motor(120, 8, non_target=non_target)
            self.assertEqual(len(trials), 120)
            self.assertEqual({t.visual_value == "B" for t in trials}, {not non_target})
            if non_target:
                self.assertEqual(len({t.visual_value for t in trials}), 6)
            for key, correct in (("right" if non_target else "left", 1),
                                 ("left" if non_target else "right", 0)):
                trial = trials[0]
                trial.meta.update(stim_duration_s=.5, response_deadline_s=2, minimum_valid_rt_s=.1)
                row = score_final_trial(trial, Response(keys=[KeyPress(key, .25)]), cfg=cfg)
                self.assertEqual(row["correct"], correct)
                self.assertEqual(row["target_present"], int(not non_target))

    def test_nontarget_calibration_stops_independently(self):
        cfg = config()
        predicate, state = motor_stop_factory(cfg)
        other, other_state = motor_stop_factory(cfg)
        rows = []
        for _ in range(10):
            row = dict(correct=1, response_class="correct_rejection",
                       expected_response="right", rt_ms=250)
            rows.append(row)
            stopped = predicate(row, rows)
        self.assertTrue(stopped)
        self.assertEqual(state["reason"], "sample_complete")
        self.assertFalse(other(row, []))
        self.assertEqual(other_state["reason"], "maximum_attempts")

    def test_bimodal_randomization_has_no_quota_or_run_limit(self):
        trials = generate_final_bimodal(3000, 12, transition_quota_each=99999)
        modalities = [t.meta["bimodal_modality"] for t in trials]
        self.assertEqual(modalities, [t.meta["bimodal_modality"] for t in
                                     generate_final_bimodal(3000, 12, transition_quota_each=0)])
        self.assertNotEqual(modalities, [t.meta["bimodal_modality"] for t in
                                        generate_final_bimodal(3000, 13)])
        transitions = {t.meta["transition"] for t in trials}
        self.assertTrue({"audio_to_visual", "visual_to_audio", "audio_to_audio",
                         "visual_to_visual"}.issubset(transitions))
        self.assertTrue(any(len(set(modalities[i:i+6])) == 1 for i in range(2995)))
        for i in (0, 1000, 2000):
            self.assertEqual(trials[i].meta["transition"], "start")
        self.assertEqual(generate_final_bimodal(0, 1), [])

    def test_practice_and_plan_include_second_motor_block(self):
        cfg = config()
        trials = generate_final_warmup("motor_nontarget", cfg, 2)
        self.assertEqual(len(trials), 5)
        self.assertTrue(all(t.visual_value != "B" and t.meta["is_warmup"] for t in trials))
        stages = []
        main = generate_final_motor(2, 3, non_target=True)
        run_final_stage(trials=main, cfg=cfg, warmup_seed=4,
                        run_main=lambda ts: stages.append(("main", len(ts))),
                        run_warmup=lambda ts: stages.append(("warmup", len(ts))))
        self.assertEqual(stages, [("warmup", 5), ("main", 2)])
        plan = build_resolved_run_plan(cfg)
        self.assertEqual([b["block"] for b in plan["blocks"][:4]], list(MOTOR_BLOCKS))
        for block, expected in (("motor_audio", "left"), ("motor_audio_nontarget", "right")):
            practice = generate_final_warmup(block, cfg, 2)
            self.assertEqual(len(practice), 5)
            for trial in practice:
                self.assertTrue(trial.audio_present and not trial.visual_present)
                self.assertEqual(trial.audio_value == "B", expected == "left")
                self.assertEqual(trial.meta["expected_response_keys"], [expected])
                self.assertEqual(trial.meta["is_warmup"], 1)
        self.assertEqual(set(t.audio_value for t in generate_final_motor(
            12, 1, modality="audio", non_target=True)), set("UXANYZ"))

    def test_static_noise_is_fine_seeded_and_changes(self):
        a = static_noise_image(64, .35, 123)
        np.testing.assert_array_equal(a, static_noise_image(64, .35, 123))
        self.assertFalse(np.array_equal(a, static_noise_image(64, .35, 124)))
        self.assertEqual(a.shape, (64, 64))
        self.assertEqual(len(np.unique(a)), 2)
        self.assertLess(abs(float(a.mean())), .03)

    def test_actual_mask_frames_and_offset_on_next_fixation(self):
        for hz in (30, 60, 100, 120, 144):
            for duration in (0, .001, .01, .1):
                with self.subTest(hz=hz, duration=duration):
                    cfg = copy.deepcopy(config())
                    cfg["_final_refresh_hz"] = hz
                    cfg["final_protocol"]["visual_mask_duration_s"] = duration
                    win = Window(hz)
                    kb = SimpleNamespace(clock=SimpleNamespace(reset=lambda: None),
                                         getKeys=lambda **kwargs: [])
                    runtime = FinalTrialRuntime(win=win, kb=kb, now=lambda: win.time, cfg=cfg)
                    def draw(name):
                        return lambda: setattr(win, "drawn", name)
                    trial = generate_final_motor(1, 1)[0]
                    trial.meta.update(stim_duration_s=.1, visual_mask_duration_s=duration,
                                      foreperiod_seed=123, response_deadline_s=2)
                    resp = runtime.cognitive(trial, draw("fix"), draw("letter"), draw("noise"))
                    runtime.finish(trial, resp, draw("fix"))
                    expected = max(1, round(duration * hz)) if duration else 0
                    self.assertEqual(win.frames.count("noise"), expected)
                    self.assertEqual(trial.meta["visual_mask_frames"], expected)
                    if expected:
                        self.assertAlmostEqual(trial.meta["actual_visual_mask_duration_ms"],
                                               round(expected / hz * 1000, 3))
                        self.assertEqual(sum(e.event_type == "visual_mask_offset" for e in resp.events), 1)

    def test_localized_instructions_and_feedback_use_the_same_fingers(self):
        for language in ("fa", "en"):
            strings = json.loads((ROOT / f"i18n/{language}.json").read_text(encoding="utf-8"))
            tokens = (("Left Arrow", "index finger", "Right Arrow", "middle finger") if language == "en"
                      else ("\u0641\u0644\u0634 \u0686\u067e", "\u0627\u0646\u06af\u0634\u062a \u0627\u0634\u0627\u0631\u0647",
                            "\u0641\u0644\u0634 \u0631\u0627\u0633\u062a", "\u0627\u0646\u06af\u0634\u062a \u0648\u0633\u0637"))
            left, index, right, middle = tokens
            for key, instruction in strings.items():
                if key.endswith("_instruction"):
                    self.assertIn("{target}", instruction)
                if not (key.endswith("_instruction") or "wrong_key" in key):
                    continue
                for line in instruction.splitlines():
                    if left in line:
                        self.assertIn(index, line)
                        self.assertNotIn(middle, line)
                    if right in line:
                        self.assertIn(middle, line)
                        self.assertNotIn(index, line)


if __name__ == "__main__":
    unittest.main()

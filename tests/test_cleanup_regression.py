"""Behavioral references captured before removal of the inactive implementations."""

import ast
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import unittest

from experiment.core.config_loader import load_config
from experiment.core.run_plan import build_resolved_run_plan, format_run_plan
from experiment.core.trial_generator import (
    generate_final_motor, generate_final_baseline, generate_final_bimodal, generate_final_cross_modal,
)


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "tests/fixtures/final_behavior_before_cleanup.json").read_text(encoding="utf-8"))


class CleanupRegressionTests(unittest.TestCase):
    def test_all_72_seeded_trial_sets_are_unchanged(self):
        cfg = load_config(str(ROOT / "config/config_user.yaml")).raw
        shared = dict(target=cfg["final_protocol"]["target_letter"], letters=cfg["stimuli"]["letters"])
        for seed in range(12):
            sets = {
                "motor": generate_final_motor(15, seed, **shared),
                "motor_nontarget": generate_final_motor(15, seed, non_target=True, **shared),
                "base_visual": generate_final_baseline(5, seed, modality="visual", **shared),
                "base_audio": generate_final_baseline(5, seed, modality="audio", **shared),
                "bi_modal": generate_final_bimodal(30, seed, **shared),
                "cross_modal": generate_final_cross_modal(30, seed, **shared),
            }
            for name, trials in sets.items():
                with self.subTest(seed=seed, block=name):
                    snapshot = [asdict(t) for t in trials]
                    if name in {"motor", "motor_nontarget"}:
                        for trial in snapshot:
                            trial["meta"]["instructed_finger"] = "middle" if name == "motor" else "index"
                    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
                    self.assertEqual(digest, REFERENCE["trial_hashes"][f"{seed}.{name}"])

    def test_active_settings_are_unchanged(self):
        cfg = load_config(str(ROOT / "config/config_user.yaml")).raw
        prior = deepcopy(REFERENCE["config"])
        for section, keys in (
            ("audio", ("runtime_generation", "letters", "digits")),
            ("keys", ("response_key",)),
            ("stimuli", ("target",)),
            ("final_protocol", ("mask_duration_s", "transition_quota_each", "visual_mask_size_scale")),
        ):
            for key in keys:
                prior[section].pop(key, None)
        prior["final_protocol"]["visual_mask_duration_s"] = 0.016
        prior["display"]["font"] = "Arial"
        prior["app"]["language"] = "en"
        prior["app"]["version"] = "8.0.0"
        prior["final_protocol"]["revision"] = "final_v8_first_response_eeg"
        prior["eeg"]["codes"].update(motor_audio=12, motor_audio_nontarget=13)
        self.assertEqual({key: cfg[key] for key in prior}, prior)

    def test_plan_and_both_display_languages_are_unchanged(self):
        cfg = load_config(str(ROOT / "config/config_user.yaml")).raw
        plan = build_resolved_run_plan(cfg)
        self.assertEqual([b["block"] for b in plan["blocks"][2:4]],
                         ["motor_audio", "motor_audio_nontarget"])
        del plan["blocks"][2:4]
        self.assertEqual(plan, dict(REFERENCE["plan"], mask_duration_s=.016, visual_mask_duration_s=.016))
        for lang in ("en", "fa"):
            prior = REFERENCE["plan_texts"][lang].replace(
                "Bimodal/cross-modal order: 50 trials per segment, alternating three times.",
                "Bimodal and cross-modal segments alternate.",
            )
            self.assertEqual(format_run_plan(plan, lang=lang), prior.replace("mask: 10 ms", "mask: 16 ms"))

    def test_no_remaining_local_import_points_to_a_removed_module(self):
        paths = [ROOT / "main.py", *ROOT.joinpath("experiment").rglob("*.py")]
        for path in paths:
            module = list(path.relative_to(ROOT).with_suffix("").parts)
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if not isinstance(node, ast.ImportFrom):
                    continue
                if node.level:
                    parts = module[:-node.level] + (node.module or "").split(".")
                elif (node.module or "").startswith("experiment"):
                    parts = node.module.split(".")
                else:
                    continue
                target = ROOT.joinpath(*filter(None, parts))
                self.assertTrue(target.with_suffix(".py").exists() or target.joinpath("__init__.py").exists(),
                                f"{path.name}:{node.lineno}: {node.module}")


if __name__ == "__main__":
    unittest.main()

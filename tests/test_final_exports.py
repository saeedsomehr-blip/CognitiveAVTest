"""Exercise saved raw/summary output without requiring a display or PsychoPy."""

import ast
import csv
import json
import random
import secrets
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import openpyxl
import yaml

from experiment.core.final_report import final_summary_sheets
from experiment.core.event_rows import response_event_rows
from experiment.core.final_scoring import score_final_trial
from experiment.core.final_session import write_final_session_metadata
from experiment.core.final_warmup import FINAL_WARMUP_TRIALS, final_warmup_count, run_final_stage
from experiment.core.logger import TrialLogger, EventLogger
from experiment.core.motor_stability import motor_stop_factory
from experiment.core.trial_generator import (
    generate_final_motor, generate_final_baseline, generate_final_bimodal, generate_final_cross_modal,
)
from experiment.core.types import EventLog, FINAL_BLOCKS, MOTOR_BLOCKS, Response, KeyPress
from experiment.core.visual_mask import VISUAL_MASK_KIND
from experiment.core.workbook import write_summary_report_workbook


ROOT = Path(__file__).resolve().parents[1]


def sample_row(**overrides):
    row = dict(block="bi_modal", modality="visual", target_present="1", correct="1",
               expected_response="left", timing_class="valid", error_type="correct", rt_ms="300",
               transition="audio_to_visual", minimum_valid_rt_s="0.1", response_deadline_s="2")
    row.update(overrides)
    return row


def load_protocol_functions(names, **overrides):
    source = ast.parse((ROOT / "experiment/final_protocol.py").read_text(encoding="utf-8"))
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    selected = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name in names]
    module = ast.fix_missing_locations(ast.Module(body=[future, *selected], type_ignores=[]))
    import hashlib
    import re
    env = dict(globals(), hashlib=hashlib, re=re, **overrides)
    exec(compile(module, "final_protocol_export_test", "exec"), env)
    return env


def protocol_runner(*, interrupt_nontarget=False, fail_summary=False):
    """Run orchestration and exports with device-dependent trial runners stubbed."""
    env = load_protocol_functions({
        "_safe_token", "_unique_run_base", "_final_trigger_code",
        "_decorate_timing", "run_final_protocol",
    })
    eeg = SimpleNamespace(available=False, enabled=False, sent_count=0, failure_count=0, last_error=None,
                          max_send_ms=0, close=lambda: None)
    env.update(EEGTrigger=SimpleNamespace(from_config=lambda cfg: eeg),
               StimuliFactory=lambda win, cfg: object(), load_strings=lambda lang: None,
               _preload_audio=lambda *args: {})
    if fail_summary:
        env["write_summary_report_workbook"] = Mock(side_effect=RuntimeError("simulated export failure"))

    def run_trials(*, trials, cfg, logger, event_logger, stop_predicate=None, **kwargs):
        rows = []
        for trial in trials:
            trial.meta.update(response_deadline_s=2, eeg_stimulus_code=env["_final_trigger_code"](trial, cfg))
            if trial.block.value.startswith("motor"):
                trial.meta.update(visual_mask_duration_s=0, auditory_mask_duration_s=0)
            onset = float(trial.meta["phase_trial_index"])
            keys = [KeyPress(key, .25, t_mono_s=onset+.25) for key in trial.meta["expected_response_keys"]]
            response = Response(keys=keys, stim_onset_mono_s=onset,
                                events=[EventLog("stimulus_onset", wall_s=1_700_000_000, mono_s=onset)])
            row = score_final_trial(trial, response, cfg=cfg, planned_onset_s=onset - .001)
            logger.write_row(row)
            event_logger.write_rows(response_event_rows(trial=trial, resp=response))
            rows.append(row)
            if (interrupt_nontarget and trial.block.value == "motor_nontarget"
                    and trial.meta.get("phase") != "warmup" and len(rows) == 3):
                raise RuntimeError("simulated interruption")
            if stop_predicate is not None and stop_predicate(row, rows):
                break
        return rows

    def run_motor_trials(**kwargs):
        return run_trials(**kwargs)

    env.update(_run_trials=run_trials, _run_motor_trials=run_motor_trials)
    return env["run_final_protocol"]


class FinalExportTests(unittest.TestCase):
    def test_correct_response_rt_excludes_errors_and_no_response(self):
        rows = [sample_row(), sample_row(), sample_row()]
        rows[0]["rt_ms"] = "200"
        rows[1].update(correct="0", rt_ms="900", error_type="commission")
        rows[2].update(correct="1", target_present="0", expected_response="none", timing_class="no_response", rt_ms="")
        rows.append(sample_row(rt_ms="99"))
        sheets = dict(final_summary_sheets(rows, [], []))
        headers, result = sheets["Block Summary"][:2]
        result = dict(zip(headers, result))
        self.assertEqual(result["correct_response_rt_n"], 1)
        self.assertEqual(result["mean_correct_rt_ms"], 200)
        self.assertEqual(result["correct_trials"], 3)
        self.assertEqual(result["accuracy_pct"], 75)
        self.assertEqual(result["correct_rt_excluded_n"], 1)
        self.assertEqual(result["target_correct_trials"], 2)
        self.assertEqual(result["nontarget_accuracy_pct"], 100)

    def test_late_is_counted_from_timing_class(self):
        row = sample_row()
        row.update(correct="0", timing_class="late", error_type="commission")
        headers, values = dict(final_summary_sheets([row], [], []))["Block Summary"][:2]
        result = dict(zip(headers, values))
        self.assertEqual(result["late_responses"], 1)
        self.assertEqual(result["wrong_or_extra_responses"], 0)

    def test_metric_values_recomputed_from_csv_and_warmups_excluded(self):
        rows = [sample_row(), sample_row(), sample_row()]
        rows[0].update(transition="visual_to_visual", rt_ms="200")
        rows[1].update(transition="audio_to_visual", rt_ms="350")
        rows[2].update(transition="audio_to_visual", rt_ms="999", phase="warmup", is_warmup="1")
        sheets = dict(final_summary_sheets(rows, [{"field": "final.visual_shift_cost_ms", "value": 9999}], []))
        summary = dict(sheets["Summary"][1:])
        self.assertEqual(summary["final.visual_shift_cost_ms"], 150)
        self.assertEqual(summary["final.audio_to_visual_rt_n"], 1)
        self.assertEqual(summary["final.visual_to_visual_rt_n"], 1)
        missing = dict(final_summary_sheets([rows[1]], [], []))["Summary"]
        self.assertEqual(dict(missing[1:])["final.visual_shift_cost_ms"], "")

    def test_empty_session_is_identified_and_not_zero_accuracy(self):
        info = [dict(field="protocol", value="final_v2"), dict(field="participant_id", value="test"),
                dict(field="completion_status", value="partial")]
        sheets = dict(final_summary_sheets([], info, []))
        self.assertEqual(dict(sheets["Summary"][1:])["participant_id"], "test")
        self.assertEqual(len(sheets["Block Summary"]), 1)

    def run_session(self, directory, *, warmup_enabled=True, **options):
        cfg = yaml.safe_load((ROOT / "config/config_user.yaml").read_text(encoding="utf-8"))
        cfg["final_protocol"]["warmup_enabled"] = warmup_enabled
        for key, subdir in (("data_raw_dir", "raw"), ("data_events_dir", "events"), ("data_summary_dir", "summary")):
            cfg["paths"][key] = str(Path(directory) / subdir)
        runner = protocol_runner(**options)
        result = runner(cfg=cfg, win=SimpleNamespace(recordFrameIntervals=False), kb=None,
                        participant_id="export_test", refresh_hz=60)
        return cfg, result

    def test_full_protocol_exports_current_schema_and_numeric_excel(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg, result = self.run_session(directory)
            with result["raw_path"].open(encoding="utf-8", newline="") as source:
                rows = list(csv.DictReader(source))
            self.assertEqual(list(dict.fromkeys(row["block"] for row in rows))[:4], list(MOTOR_BLOCKS))
            self.assertEqual({row["block"] for row in rows}, set(FINAL_BLOCKS))
            self.assertEqual([int(row["phase_trial_index"]) for row in rows], list(range(1, len(rows)+1)))
            keys = ("participant_id", "session_id", "phase", "phase_trial_index", "task_version", "protocol_revision")
            with result["event_path"].open(encoding="utf-8", newline="") as source:
                events = list(csv.DictReader(source))
            self.assertEqual([tuple(event[key] for key in keys) for event in events],
                             [tuple(row[key] for key in keys) for row in rows])
            self.assertEqual(events[0]["event_wall_epoch_s"], "1700000000")
            with result["warmup_path"].open(encoding="utf-8", newline="") as source:
                practice = list(csv.DictReader(source))
            self.assertEqual([int(row["phase_trial_index"]) for row in practice], list(range(1, len(practice)+1)))
            self.assertTrue(all(row["phase"] == "warmup" for row in practice))
            self.assertEqual(rows[0]["task_version"], "8.0.0")
            self.assertEqual(rows[0]["response_mono_s"], "1.25")
            self.assertEqual(rows[0]["planned_stim_onset_mono_s"], "0.999")
            self.assertEqual(rows[0]["rt_eligible"], "1")
            for name in ("session_seed", "foreperiod_seed", "refresh_hz", "minimum_valid_rt_s",
                         "visual_mask_frames", "actual_visual_mask_duration_ms", "visual_mask_grid",
                         "visual_mask_contrast", "instructed_finger", "eeg_stimulus_code"):
                self.assertIn(name, rows[0])
            self.assertNotIn("mask_duration_s", rows[0])
            self.assertNotIn("bimodal_modality", rows[0])
            for row in rows:
                self.assertNotIn("_up", row["target_rule"])
                self.assertNotIn("_down", row["target_rule"])
                if row["block"] == "motor_nontarget":
                    self.assertEqual(row["eeg_stimulus_code"], "11")
                    self.assertEqual(row["instructed_finger"], "middle")
                    self.assertEqual(row["expected_response"], "right")
                    self.assertEqual(row["correct"], "1")
                if row["block"] in MOTOR_BLOCKS[2:]:
                    is_target = row["block"] == "motor_audio"
                    self.assertEqual(row["eeg_stimulus_code"], "12" if is_target else "13")
                    self.assertEqual(row["expected_response"], "left" if is_target else "right")
                    self.assertEqual(row["modality"], "audio")
                    self.assertEqual(row["visual_letter"], "")
                    self.assertEqual(row["visual_target_present"], "")
                    self.assertEqual(row["audio_target_present"], str(int(is_target)))
                    self.assertEqual(row["correct"], "1")
                self.assertEqual(row["instructed_finger"],
                                 {"left": "index", "right": "middle", "none": ""}[row["expected_response"]])
            record = json.loads(result["session_metadata_path"].read_text(encoding="utf-8"))
            self.assertEqual(record["export_schema_version"], 2)
            self.assertEqual(record["settings"]["final_protocol"]["motor"], cfg["final_protocol"]["motor"])
            self.assertNotIn("transition_quota_each", record["settings"]["final_protocol"])
            self.assertEqual(record["motor_calibration"]["motor_nontarget"]["reason"], "sample_complete")
            for block in MOTOR_BLOCKS[2:]:
                self.assertEqual(record["motor_calibration"][block]["reason"], "sample_complete")
                self.assertEqual(record["motor_calibration"][block]["valid_trials"], 10)
            book = openpyxl.load_workbook(result["summary_path"], data_only=True)
            self.assertEqual(book.sheetnames, ["Summary", "Block Summary", "Bimodal Transitions",
                                               "Cross-modal Conditions", "Warmup Summary", "Data Quality"])
            summary = dict(book["Summary"].values)
            self.assertEqual(summary["visual_mask_kind"], VISUAL_MASK_KIND)
            self.assertEqual(dict(book["Data Quality"].values)["motor_nontarget_stop_reason"], "sample_complete")
            self.assertEqual(summary["motor_nontarget_valid_trials"], 10)
            self.assertEqual(summary["motor_nontarget_target_valid_trials"], 10)
            blocks = list(book["Block Summary"].values)
            self.assertEqual(sum(row[2] for row in blocks[1:]), len(rows))
            self.assertTrue(all(isinstance(row[2], int) for row in blocks[1:]))
            warmup = list(book["Warmup Summary"].values)
            self.assertEqual(sum(row[2] for row in warmup[1:]), 60)
            forbidden = {"isi_s", "number_of_distractors", "mismatched_inputs", "false_alarm_rate_pct",
                         "hit_rate_pct", "mean_isi_s", "audio_scheduled_ptb_s", "visual_mask_seed"}
            for sheet in book:
                self.assertFalse(forbidden.intersection(cell.value for cell in sheet[1]))
            book.close()

    def test_interrupted_block_saved_rows_are_counted(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                self.run_session(directory, interrupt_nontarget=True)
            metadata_file = next(Path(directory).rglob("*-session.json"))
            record = json.loads(metadata_file.read_text(encoding="utf-8"))
            self.assertEqual(record["motor_calibration"]["motor_nontarget"]["reason"], "interrupted")
            self.assertEqual(record["run"]["completed_trials.motor_nontarget"], 3)
            book = openpyxl.load_workbook(next(Path(directory).rglob("*-summary.xlsx")), data_only=True)
            summary = dict(book["Data Quality"].values)
            self.assertEqual(summary["completion_status"], "error")
            self.assertEqual(summary["motor_nontarget_stop_reason"], "interrupted")
            self.assertEqual(book["Block Summary"].cell(3, 3).value, 3)
            book.close()

    def test_raw_metadata_survives_summary_export_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            _, result = self.run_session(directory, fail_summary=True)
            self.assertIsNone(result["summary_path"])
            self.assertTrue(result["raw_path"].exists())
            self.assertTrue(result["session_metadata_path"].exists())

    def test_raw_write_failure_allows_completion_and_is_reported_in_workbook(self):
        original = TrialLogger._write_bytes

        def fail_persistently(logger, file, data):
            if logger.path.name.endswith("-raw.csv") and (
                logger.attempted == 3 or str(file.name).endswith(".csv.tmp")
            ):
                raise OSError("simulated raw CSV failure")
            return original(file, data)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(TrialLogger, "_write_bytes", fail_persistently),
        ):
            _, result = self.run_session(directory)
            self.assertTrue(result["completed"])
            book = openpyxl.load_workbook(result["summary_path"], data_only=True)
            quality = dict(book["Data Quality"].values)
            self.assertEqual(quality["completion_status"], "complete")
            self.assertEqual(quality["storage_status"], "error")
            self.assertIn("simulated raw CSV failure", quality["storage_errors"])
            self.assertEqual(quality["rows_saved.main_trials"], 2)
            self.assertGreater(quality["rows_expected.main_trials"], 2)
            book.close()

    def test_transient_csv_write_failure_is_recovered_after_acquisition(self):
        original = TrialLogger._write_bytes
        failed = False

        def fail_once(logger, file, data):
            nonlocal failed
            if logger.attempted == 3 and not failed:
                failed = True
                raise OSError("simulated transient failure")
            return original(file, data)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(TrialLogger, "_write_bytes", fail_once),
            patch.object(TrialLogger, "_COMPACT_AT_BYTES", 1),
        ):
            logger = TrialLogger(directory, "transient")
            for index in range(4):
                logger.write_row({"trial_index": index, "text": f"quoted, line\nrow {index}"})
                if index < 3:
                    logger.checkpoint()
            logger.close()
            self.assertTrue(logger.recovered)
            rows = logger.read_saved_rows()
            self.assertEqual(len(rows), logger.attempted)
            self.assertEqual(rows, [{"trial_index": str(i), "text": f"quoted, line\nrow {i}"} for i in range(4)])
            self.assertIn("simulated transient failure", logger.errors[0])

    def test_disabled_warmup_has_no_practice_sheet_or_file(self):
        with tempfile.TemporaryDirectory() as directory:
            _, result = self.run_session(directory, warmup_enabled=False)
            self.assertIsNone(result["warmup_path"])
            book = openpyxl.load_workbook(result["summary_path"], data_only=True)
            self.assertNotIn("Warmup Summary", book.sheetnames)
            self.assertEqual(dict(book["Summary"].values)["warmup_enabled"], 0)
            book.close()


if __name__ == "__main__":
    unittest.main()

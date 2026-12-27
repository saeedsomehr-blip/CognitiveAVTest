"""Hand-calculated endpoint, input-isolation, and exported artifact checks."""
import csv
import hashlib
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from data.analysis_tool.analyze import main, parse_args, parse_selection
from data.analysis_tool.final_analysis import (
    CURRENT_REVISION, build_analysis, load_runs, summarize, valid_rt,
)
from data.analysis_tool.final_report import render_final_report, write_final_workbook


def row(**changes):
    value = dict(participant_id="001", session_id="run-1", final_protocol="final_v2",
                 protocol_revision=CURRENT_REVISION, block="bi_modal", trial_index="1",
                 segment="1", modality="visual", target_present="1", expected_response="left",
                 correct="1", timing_class="valid", error_type="correct", rt_ms="300",
                 response_keys="left", transition="audio_to_visual", cross_modal_condition="",
                 minimum_valid_rt_s="0.1", response_deadline_s="1.2", phase="main", is_warmup="0")
    value.update(changes)
    return value


def run(rows, **changes):
    value = dict(participant_id="001", session_id="run-1", file="example-raw.csv", rows=rows)
    value.update(changes)
    return value


def write_csv(path, rows, fields=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or sorted(set().union(*(r.keys() for r in rows))))
        writer.writeheader()
        writer.writerows(rows)


class AnalysisCalculationTests(unittest.TestCase):
    def test_eeg_export_matches_final_trial_onset_and_ignores_restarts(self):
        from experiment.core.event_rows import trigger_event_rows
        from experiment.core.eeg_trigger import TriggerRecord
        from experiment.core.trial_generator import generate_final_motor
        from experiment.core.types import Response

        trial = generate_final_motor(1, 1)[0]
        attempts = [
            TriggerRecord(10, 1, 1.001, stimulus_onset_s=1.0, sequence=1),
            TriggerRecord(10, 3, 3.001, stimulus_onset_s=3.0, sequence=4),
        ]
        response = Response(stim_onset_mono_s=3.0)
        events = trigger_event_rows(trial, attempts, response, scored=True)
        self.assertEqual([item["eeg_epoch_status"] for item in events], ["aborted", "included"])
        events.extend(trigger_event_rows(trial, attempts[-1:], response, scored=False))
        self.assertEqual(events[-1]["eeg_epoch_status"], "unscored")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "raw" / "001" / "test-raw.csv"
            events_file = root / "events" / "001" / "test-events.csv"
            trials = [row(block="motor", stim_onset_mono_s="3.0", eeg_stimulus_code="10")]
            write_csv(events_file, [dict(item, participant_id="001", session_id="run-1", phase="main")
                                    for item in events])
            model = build_analysis([run(trials, file=str(raw))])
            self.assertEqual([item["eeg_marker_sequence"] for item in model["eeg_onsets"]], [4])
            report = root / "analysis.xlsx"
            write_final_workbook(report, model, "test")
            book = load_workbook(report, data_only=True)
            self.assertEqual(book["EEG Onsets"]["F2"].value, 4)
            book.close()

    def test_target_accuracy_excludes_withholding_and_right_non_targets(self):
        rows = [row(), row(correct="0", error_type="omission", timing_class="no_response", rt_ms=""),
                *[row(target_present="0", expected_response="right", response_keys="right") for _ in range(2)],
                *[row(target_present="0", expected_response="none", response_keys="", timing_class="no_response", rt_ms="") for _ in range(4)],
                row(target_present="0", expected_response="none", correct="0", error_type="commission")]
        result = summarize(rows)
        self.assertAlmostEqual(result["accuracy_pct"], 100 * 7 / 9)
        self.assertEqual(result["target_accuracy_pct"], 50)
        self.assertEqual(result["target_trials"], 2)
        self.assertEqual(result["target_correct_trials"], 1)

    def test_no_targets_produces_blank_accuracy(self):
        rows = [row(target_present="0", expected_response="none", response_keys="", timing_class="no_response", rt_ms="")]
        result = summarize(rows)
        self.assertEqual(result["accuracy_pct"], 100)
        self.assertIsNone(result["target_accuracy_pct"])
        self.assertEqual(result["target_trials"], 0)
        self.assertIsNone(summarize([])["target_accuracy_pct"])
        self.assertEqual(summarize([row(correct="0")])["target_accuracy_pct"], 0)

    def test_accuracy_rt_population_and_sample_sd(self):
        rows = [row(rt_ms="200"), row(rt_ms="400"),
                row(correct="0", error_type="commission", rt_ms="900"),
                row(target_present="0", expected_response="none", response_keys="",
                    timing_class="no_response", rt_ms="")]
        result = summarize(rows)
        self.assertEqual(result["trials"], 4)
        self.assertEqual(result["accuracy_pct"], 75)
        self.assertEqual(result["correct_rt_n"], 2)
        self.assertEqual(result["median_rt_ms"], 300)
        self.assertEqual(result["mean_rt_ms"], 300)
        self.assertAlmostEqual(result["sd_rt_ms"], 141.4213562373)

    def test_invalid_rts_are_never_zero_or_used(self):
        for rt in ("", "NaN", "inf", "-inf", "-5", "0", "99", "1201", "bad"):
            with self.subTest(rt=rt):
                self.assertIsNone(valid_rt(row(rt_ms=rt)))
        self.assertEqual(valid_rt(row(rt_ms="100")), 100)
        self.assertEqual(valid_rt(row(rt_ms="1200")), 1200)
        self.assertIsNone(summarize([])["accuracy_pct"])
        self.assertIsNone(summarize([])["median_rt_ms"])
        self.assertIsNone(summarize([row()])["sd_rt_ms"])
        self.assertEqual(summarize([row(rt_ms="NaN")])["correct_rt_excluded_n"], 1)

    def test_early_late_and_anticipatory_excluded(self):
        for changes in (dict(timing_class="early"), dict(timing_class="late"),
                        dict(anticipatory_response_count="1"), dict(phase="warmup"),
                        dict(is_warmup="1")):
            self.assertIsNone(valid_rt(row(**changes)))

    def test_error_categories_are_exclusive_and_right_omission_is_an_omission(self):
        rows = [row(correct="0", timing_class="early", error_type="early"),
                row(correct="0", timing_class="late", error_type="commission"),
                row(correct="0", timing_class="no_response", error_type="omission",
                    target_present="0", expected_response="right", response_keys="", rt_ms=""),
                row(correct="0", error_type="commission")]
        result = summarize(rows)
        self.assertEqual([result[k] for k in ("early", "late", "omissions", "wrong_or_extra", "other_errors")], [1, 1, 1, 1, 0])

    def test_non_target_right_responses_have_rt_but_never_enter_costs(self):
        rows = [row(rt_ms="500"), row(rt_ms="300", transition="visual_to_visual"),
                row(target_present="0", expected_response="right", response_keys="right", rt_ms="1000"),
                row(rt_ms="999", phase="warmup", is_warmup="1")]
        model = build_analysis([run(rows)])
        self.assertEqual(model["blocks"][0]["trials"], 3)
        self.assertEqual(model["blocks"][0]["correct_rt_n"], 3)
        self.assertEqual(model["costs"][0]["cost_ms"], 200)
        self.assertEqual(model["costs"][0]["first_rt_n"], 1)
        self.assertIn("sparse", model["costs"][0]["status"])

    def test_hand_calculated_six_costs(self):
        rows = [row(rt_ms="450"), row(rt_ms="550"),
                row(transition="visual_to_visual", rt_ms="300"),
                row(modality="audio", transition="visual_to_audio", rt_ms="600"),
                row(modality="audio", transition="audio_to_audio", rt_ms="400"),
                row(block="base_visual", rt_ms="250"), row(block="base_audio", rt_ms="350"),
                row(block="cross_modal", cross_modal_condition="both_targets", rt_ms="650"),
                row(transition="start", rt_ms="1000")]
        model = build_analysis([run(rows)])
        self.assertEqual([r["cost_ms"] for r in model["costs"]], [200, 200, 250, 250, 400, 300])

    def test_missing_cells_and_recorded_segments(self):
        model = build_analysis([run([row(segment="2")])])
        self.assertIsNone(model["costs"][0]["cost_ms"])
        self.assertEqual(model["costs"][0]["status"], "unavailable")
        segments = [r for r in model["segments"] if r["block"] == "bi_modal"]
        self.assertEqual([r["trials"] for r in segments], [0, 1, 0])
        self.assertEqual(model["runs"][0]["observed_coverage"], "partial observed coverage")

    def test_sessions_and_motor_fingers_stay_separate(self):
        motor = row(block="motor", rt_ms="200", premature_restart_count="2", premature_keypress_count="3")
        nontarget = row(block="motor_nontarget", target_present="0", expected_response="right", response_keys="right", rt_ms="350")
        model = build_analysis([run([motor, nontarget]), run([row(rt_ms="900")], session_id="run-2")])
        self.assertEqual(len(model["runs"]), 2)
        self.assertEqual([r["median_rt_ms"] for r in model["motor"]], [200, 350])
        self.assertEqual([r["finger"] for r in model["motor"]], ["index", "middle"])
        self.assertEqual(model["motor"][0]["restarts"], 2)
        self.assertIsNone(model["costs"][0]["cost_ms"])

    def test_motor_fingers_remain_tied_to_the_recorded_revision(self):
        from data.analysis_tool.final_analysis import AUDIO_ALIGNMENT_REVISION, PREVIOUS_REVISION

        for revision in (AUDIO_ALIGNMENT_REVISION, PREVIOUS_REVISION):
            old = row(block="motor", protocol_revision=revision)
            self.assertEqual(build_analysis([run([old])])["motor"][0]["finger"], "middle")


class AnalysisInputTests(unittest.TestCase):
    def test_flat_nested_old_and_warmup_inputs_and_raw_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "a-raw.csv", [row()])
            write_csv(root / "folder" / "b-raw.csv", [row(participant_id="002", session_id="run-2")])
            write_csv(root / "old-raw.csv", [row(protocol_revision="old_revision")])
            write_csv(root / "practice-raw.csv", [row(phase="warmup")])
            write_csv(root / "ignored-warmup.csv", [row()])
            before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*.csv")}
            runs, warnings = load_runs(root)
            self.assertEqual([r["participant_id"] for r in runs], ["001", "002"])
            self.assertEqual(len(warnings), 1)
            self.assertIn("older-task", warnings[0])
            self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*.csv")})

    def test_duplicate_copies_count_once_and_conflicting_copies_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "a-raw.csv", [row()])
            write_csv(root / "b-raw.csv", [row()])
            runs, warnings = load_runs(root)
            self.assertEqual(len(runs), 1)
            self.assertIn("identical duplicate", warnings[0])
            write_csv(root / "c-raw.csv", [row(rt_ms="400")])
            runs, warnings = load_runs(root)
            self.assertEqual(runs, [])
            self.assertTrue(any("conflicting" in w for w in warnings))

    def test_invalid_schemas_and_contradictory_rows_are_excluded(self):
        cases = [dict(correct="bad"), dict(expected_response="up"), dict(response_keys="right"),
                 dict(modality="audio", transition="audio_to_visual"), dict(segment=""),
                 dict(trial_index="1.5"), dict(minimum_valid_rt_s="nan"),
                 dict(block="cross_modal", cross_modal_condition="neither_target")]
        for changes in cases:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                write_csv(Path(tmp) / "bad-raw.csv", [row(**changes)])
                runs, warnings = load_runs(tmp)
                self.assertEqual(runs, [])
                self.assertIn("Skipped unusable", warnings[0])
        with tempfile.TemporaryDirectory() as tmp:
            write_csv(Path(tmp) / "bad-raw.csv", [{k: v for k, v in row().items() if k != "rt_ms"}])
            self.assertIn("rt_ms", load_runs(tmp)[1][0])

    def test_duplicate_trial_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_csv(Path(tmp) / "bad-raw.csv", [row(), row()])
            self.assertEqual(load_runs(tmp)[0], [])
            self.assertIn("duplicate trial", load_runs(tmp)[1][0])

    def test_optional_metadata_does_not_supply_calculated_rt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "a-raw.csv", [row(block="motor")])
            metadata = dict(session=dict(participant_id="001", session_id="run-1"),
                            run=dict(completion_status="partial", **{"final.visual_shift_cost_ms": 9999}),
                            motor_calibration=dict(motor=dict(reason="interrupted", target_valid_trials=10)))
            (root / "a-session.json").write_text(json.dumps(metadata), encoding="utf-8")
            runs, warnings = load_runs(root)
            model = build_analysis(runs, warnings)
            self.assertEqual(model["runs"][0]["saved_completion"], "partial")
            self.assertEqual(model["motor"][0]["saved_stop_reason"], "interrupted")
            self.assertEqual(model["motor"][0]["median_rt_ms"], 300)
            self.assertIsNone(model["costs"][0]["cost_ms"])
            metadata["session"]["participant_id"] = "wrong"
            (root / "a-session.json").write_text(json.dumps(metadata), encoding="utf-8")
            self.assertTrue(any("identity" in w for w in load_runs(root)[1]))
            metadata["session"]["participant_id"] = "001"
            metadata["motor_calibration"]["motor"] = None
            (root / "a-session.json").write_text(json.dumps(metadata), encoding="utf-8")
            self.assertTrue(any("calibration state" in w for w in load_runs(root)[1]))


class ParticipantSelectionTests(unittest.TestCase):
    participants = ["000", "P001", "P002", "P003", "P004", "P005"]

    def test_multiple_menu_numbers_with_spaces_commas_or_mixed_separators(self):
        expected = self.participants[1:]
        for selection in ("2,3,4,5,6", "2 3 4 5 6", "2, 3 4,5 6", "#2,#3,#4,#5,#6", "2،3،4،5،6"):
            with self.subTest(selection=selection):
                self.assertEqual(parse_selection(selection, self.participants), expected)

    def test_ids_leading_zeros_duplicates_and_all(self):
        self.assertEqual(parse_selection("000", self.participants), ["000"])
        self.assertEqual(parse_selection("P001,3 P003", self.participants), self.participants[1:4])
        self.assertEqual(parse_selection("2,#2,P001", self.participants), ["P001"])
        self.assertIsNone(parse_selection("  ", self.participants))
        self.assertEqual(parse_selection("2", ["2", "other"]), ["2"])
        self.assertEqual(parse_selection("#2", ["2", "other"]), ["other"])

    def test_invalid_selections_fail_as_a_whole(self):
        for selection in ("2,unknown", "0", "7", "#bad", ",,,", "2,-1"):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                parse_selection(selection, self.participants)

    def test_cli_accepts_multiple_and_repeated_exact_ids(self):
        args = parse_args(["--participant", "000", "P001", "--participant", "P003"])
        self.assertEqual(args.participant, ["000", "P001", "P003"])

    def test_interactive_selection_exports_only_selected_participants(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, participant in enumerate(self.participants):
                write_csv(root / "raw" / f"{index}-raw.csv", [row(participant_id=participant, session_id=f"run-{participant}")])
            options = ["--raw-dir", str(root / "raw"), "--output-dir", str(root / "out"), "--no-open"]
            with patch("builtins.input", return_value="2,3,4,5,6"), redirect_stdout(io.StringIO()):
                self.assertEqual(main(options), 0)
            reports = list((root / "out").glob("*.html"))
            self.assertEqual(len(reports), 1)
            self.assertIn("selected-5-participants", reports[0].name)
            self.assertNotIn("run-000", reports[0].read_text(encoding="utf-8"))
            workbook = next((root / "out" / "excel").glob("*.xlsx"))
            book = load_workbook(workbook, read_only=True)
            self.assertEqual(list(dict.fromkeys(values[0] for values in book["Block Summary"].iter_rows(min_row=2, values_only=True))), self.participants[1:])
            book.close()

    def test_cli_multiple_ids_export_only_selected_participants(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, participant in enumerate(self.participants[:3]):
                write_csv(root / "raw" / f"{index}-raw.csv", [row(participant_id=participant, session_id=f"run-{participant}")])
            options = ["--raw-dir", str(root / "raw"), "--output-dir", str(root / "out"), "--participant", "000", "P002", "--excel-only"]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(options), 0)
            book = load_workbook(next((root / "out" / "excel").glob("*.xlsx")), read_only=True)
            self.assertEqual(list(dict.fromkeys(values[0] for values in book["Block Summary"].iter_rows(min_row=2, values_only=True))), ["000", "P002"])
            book.close()
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(options + ["--participant", "unknown"]), 1)
            self.assertEqual(len(list((root / "out" / "excel").glob("*.xlsx"))), 1)


class AnalysisArtifactTests(unittest.TestCase):
    def test_excel_numeric_missing_and_literal_text_and_html_escaping(self):
        model = build_analysis([run([row()], participant_id="=1+1")], ["<script>alert(1)</script>"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xlsx"
            write_final_workbook(path, model, "test")
            book = load_workbook(path, data_only=False)
            self.assertEqual(book.sheetnames, ["Charts", "RT by Trial", "Block Summary", "Response Groups", "RT Costs", "Bimodal Transitions", "Cross-modal Conditions", "Segments", "Motor Calibration", "Data Quality", "Chart Data"])
            self.assertEqual(book["Block Summary"]["A2"].value, "=1+1")
            self.assertEqual(book["Block Summary"]["A2"].data_type, "s")
            trials = book["RT by Trial"]
            saved_trial = dict(zip((cell.value for cell in trials[1]), (cell.value for cell in trials[2])))
            self.assertEqual(trials.freeze_panes, "E2")
            self.assertEqual(trials.auto_filter.ref, trials.dimensions)
            self.assertEqual(saved_trial["valid_rt_ms"], 300)
            self.assertEqual(saved_trial["rt_eligible"], 1)
            self.assertEqual(saved_trial["target_present"], 1)
            self.assertIsNone(saved_trial["phase_trial_index"])
            self.assertEqual(trials["A2"].data_type, "s")
            self.assertEqual(book["Chart Data"].sheet_state, "hidden")
            self.assertGreater(sum(len(sheet._charts) for sheet in book), 0)
            headers = [c.value for c in book["Block Summary"][1]]
            self.assertEqual(book["Block Summary"].cell(2, headers.index("median_rt_ms") + 1).value, 300)
            self.assertIsNone(book["Block Summary"].cell(2, headers.index("sd_rt_ms") + 1).value)
            cost_headers = [c.value for c in book["RT Costs"][1]]
            self.assertIsNone(book["RT Costs"].cell(2, cost_headers.index("cost_ms") + 1).value)
            book.close()
        report = render_final_report(model, "<test>")
        self.assertIn("&lt;script&gt;", report)
        self.assertNotIn("<script>alert(1)</script>", report)
        self.assertNotIn("Methods and definitions", report)
        self.assertNotIn('id="runs"', report)
        self.assertIn("&lt;test&gt;", report)

    def test_cli_selection_and_both_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "raw" / "a-raw.csv", [row()])
            write_csv(root / "raw" / "b-raw.csv", [row(participant_id="002", session_id="run-2")])
            options = ["--raw-dir", str(root / "raw"), "--output-dir", str(root / "out"), "--participant", "001", "--no-open"]
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(options), 0)
            self.assertEqual(len(list((root / "out").glob("*.html"))), 1)
            self.assertEqual(len(list((root / "out" / "excel").glob("*.xlsx"))), 1)
            self.assertNotIn("run-2", next((root / "out").glob("*.html")).read_text(encoding="utf-8"))
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(options + ["--session", "does-not-exist"]), 1)

    def test_real_protocol_exports_are_accepted_without_hardware(self):
        from test_final_exports import FinalExportTests

        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            _, result = FinalExportTests().run_session(tmp)
            runs, warnings = load_runs(Path(tmp) / "raw")
            self.assertEqual(len(runs), 1, warnings)
            self.assertEqual(warnings, [])
            model = build_analysis(runs)
            self.assertEqual(model["runs"][0]["saved_completion"], "complete")
            self.assertEqual(model["runs"][0]["observed_coverage"], "all blocks and mixed segments observed")
            self.assertEqual([r["saved_stop_reason"] for r in model["motor"]], ["sample_complete"] * 4)
            self.assertEqual([r["finger"] for r in model["motor"]], ["index", "middle", "index", "middle"])
            self.assertEqual([r["correct_rt_n"] for r in model["motor"]], [10] * 4)
            self.assertEqual(sum(r["trials"] for r in model["blocks"]), len(runs[0]["rows"]))

    def test_entrypoint_runs_from_other_working_directory(self):
        script = Path(__file__).resolve().parents[1] / "data" / "analysis_tool" / "analyze.py"
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, str(script), "--help"], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("--protocol", result.stdout)


if __name__ == "__main__":
    unittest.main()

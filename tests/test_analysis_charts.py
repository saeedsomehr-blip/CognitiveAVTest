"""Verify chart populations, missingness, SVG validity, and native chart data."""
import tempfile
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from openpyxl import load_workbook

from data.analysis_tool.final_analysis import build_analysis
from data.analysis_tool.final_charts import build_charts, render_svg
from data.analysis_tool.final_report import render_final_report, write_final_workbook
from test_analysis_tool import row, run


class AnalysisChartTests(unittest.TestCase):
    def test_target_accuracy_beside_overall_and_exported_denominator(self):
        rows = [row(block="base_visual"),
                row(block="base_visual", correct="0", error_type="omission", timing_class="no_response", rt_ms=""),
                *[row(block="base_visual", target_present="0", expected_response="none", response_keys="", timing_class="no_response", rt_ms="") for _ in range(6)]]
        model = build_analysis([run(rows)])
        accuracy = next(c for c in build_charts(model) if c["title"] == "Accuracy by task")
        self.assertEqual([s["name"] for s in accuracy["series"]], ["All trials", "Target trials"])
        self.assertEqual([s["values"] for s in accuracy["series"]], [[87.5], [50]])
        self.assertEqual([s["counts"] for s in accuracy["series"]], [[8], [2]])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "accuracy.xlsx"
            write_final_workbook(path, model, "test")
            book = load_workbook(path)
            sheet = book["Block Summary"]
            headers = [cell.value for cell in sheet[1]]
            self.assertEqual(headers[headers.index("accuracy_pct") + 1], "target_accuracy_pct")
            self.assertEqual(sheet.cell(2, headers.index("target_accuracy_pct")+1).value, 50)
            self.assertEqual(sheet.cell(2, headers.index("target_trials")+1).value, 2)
            self.assertEqual(sheet.cell(2, headers.index("target_correct_trials")+1).value, 1)
            book.close()
        report = render_final_report(model, "test")
        self.assertIn("Target accuracy (%)", report)

    def test_target_accuracy_includes_misses_and_excludes_right_non_targets(self):
        rows = [row(correct="0", error_type="omission", timing_class="no_response", rt_ms=""),
                row(target_present="0", expected_response="right", response_keys="right")]
        model = build_analysis([run(rows)])
        accuracy = next(c for c in build_charts(model) if c["title"] == "Accuracy by task")
        self.assertEqual(accuracy["series"][1]["values"], [0])
        self.assertEqual(accuracy["series"][1]["counts"], [1])

    def test_summary_chart_values_use_exact_calculated_cells(self):
        model = build_analysis([run([row(rt_ms="200"), row(rt_ms="400")])])
        charts = build_charts(model)
        median = next(c for c in charts if c["title"] == "Median reaction time")
        mean = next(c for c in charts if c["title"] == "Mean RT and variability")
        self.assertEqual(median["series"][0]["values"], [300])
        self.assertEqual(median["series"][0]["counts"], [2])
        self.assertEqual(mean["series"][0]["values"], [300])
        self.assertAlmostEqual(mean["series"][0]["errors"][0], 141.4213562373)

    def test_negative_and_missing_costs_are_preserved_in_svg_and_excel(self):
        model = build_analysis([run([row(rt_ms="200"), row(rt_ms="400", transition="visual_to_visual")])])
        cost = next(c for c in build_charts(model) if c["title"] == "Switch costs")
        self.assertEqual(cost["series"][0]["values"], [-200, None])
        svg = render_svg(cost)
        ET.fromstring(svg)
        self.assertIn("-200", svg)
        self.assertIn("No data", svg)
        self.assertNotIn('width="-', svg)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chart.xlsx"
            write_final_workbook(path, model, "test")
            book = load_workbook(path)
            data = book["Chart Data"]
            titles = [(cell.row, cell.value) for cell in data["A"] if isinstance(cell.value, str) and cell.value.endswith("Switch costs")]
            start = titles[0][0]
            self.assertEqual(data.cell(start+2, 2).value, -200)
            self.assertIsNone(data.cell(start+3, 2).value)
            self.assertNotIn("Runs", book.sheetnames)
            self.assertNotIn("Methods", book.sheetnames)
            book.close()

    def test_trial_chart_separates_no_rt_lane_and_errors(self):
        rows = [row(trial_index="1", rt_ms="200"),
                row(trial_index="2", correct="0", error_type="omission", timing_class="no_response", response_keys="", rt_ms=""),
                row(trial_index="3", correct="0", error_type="commission", response_keys="right", rt_ms="800"),
                row(trial_index="4", phase="warmup", rt_ms="999")]
        model = build_analysis([run(rows)])
        chart = next(c for c in build_charts(model) if c["kind"] == "scatter")
        self.assertEqual([p["trial_index"] for p in chart["points"]], [1, 2, 3])
        self.assertIsNone(chart["points"][1]["rt_ms"])
        self.assertIsNone(chart["points"][2]["valid_rt_ms"])
        svg = render_svg(chart)
        self.assertIn("No RT", svg)
        self.assertIn("Omission; no RT", svg)
        self.assertIn("Wrong / extra response", svg)
        self.assertNotIn("RT 999 ms", svg)
        self.assertNotIn("Trial 4:", svg)

    def test_segments_keep_missing_middle_point_as_gap(self):
        model = build_analysis([run([row(segment="1", rt_ms="200"), row(segment="3", rt_ms="400")])])
        chart = next(c for c in build_charts(model) if c["title"] == "Reaction time across segments")
        self.assertEqual(chart["series"][0]["values"], [200, None, 400])
        root = ET.fromstring(render_svg(chart))
        lines = root.findall('.//{http://www.w3.org/2000/svg}line')
        self.assertFalse(any(line.get("stroke") == chart["series"][0]["color"] for line in lines))

    def test_error_stacks_reconcile_to_incorrect_trials(self):
        model = build_analysis([run([row(), row(correct="0", error_type="commission"),
                                    row(correct="0", error_type="early", timing_class="early")])])
        chart = next(c for c in build_charts(model) if c["kind"] == "stack")
        self.assertEqual(sum(s["values"][0] for s in chart["series"]), 2)
        self.assertEqual(model["blocks"][0]["trials"]-model["blocks"][0]["correct_trials"], 2)

    def test_chart_sessions_are_separate_and_all_svgs_are_valid(self):
        model = build_analysis([run([row(rt_ms="200")]), run([row(rt_ms="900")], session_id="run-2")])
        charts = build_charts(model)
        medians = [c for c in charts if c["title"] == "Median reaction time"]
        self.assertEqual([c["series"][0]["values"] for c in medians], [[200], [900]])
        for chart in charts:
            svg = render_svg(chart)
            self.assertEqual(ET.fromstring(svg).tag, "{http://www.w3.org/2000/svg}svg")
            self.assertNotIn("NaN", svg)
            self.assertNotIn("Infinity", svg)
        report = render_final_report(model, "test")
        self.assertIn('id="session-filter"', report)
        self.assertIn('id="block-filter"', report)
        self.assertEqual(report.count('role="tab"'), 9)
        self.assertIn('id="page-quality"', report)
        self.assertEqual(report.count('<svg '), len(charts))
        self.assertNotIn('id="methods"', report)
        self.assertNotIn("Compatibility signature", report)

    def test_reused_session_ids_keep_participants_and_trials_separate(self):
        runs = [run([row(participant_id=p, rt_ms=rt)], participant_id=p)
                for p, rt in (("B", "420"), ("A", "240"))]
        model = build_analysis(runs)
        charts = build_charts(model)
        scatter = [chart for chart in charts if chart["kind"] == "scatter"]
        self.assertEqual([[p["participant_id"] for p in chart["points"]] for chart in scatter],
                         [["B"], ["A"]])
        with patch("data.analysis_tool.final_report.build_charts") as rebuild:
            render_final_report(model, "test", charts=charts)
            rebuild.assert_not_called()

    def test_participant_comparisons_show_sessions_without_pooling(self):
        model = build_analysis([run([row(rt_ms="200")]), run([row(rt_ms="900")], session_id="run-2")])
        charts = build_charts(model)
        comparison = next(c for c in charts if c["title"] == "Reaction time by participant")
        self.assertEqual(len(comparison["labels"]), 2)
        self.assertNotEqual(*comparison["labels"])
        bimodal = next(s for s in comparison["series"] if s["name"] == "Bimodal")
        self.assertEqual(bimodal["values"], [200, 900])
        self.assertEqual(bimodal["counts"], [1, 1])

    @unittest.skipUnless(shutil.which("node"), "Node is needed only for this UI-script check")
    def test_tab_session_and_task_controls(self):
        model = build_analysis([run([row()]), run([row()], session_id="run-2")])
        report = render_final_report(model, "test")
        script = re.search(r"<script>(.*?)</script>", report, re.S).group(1)
        harness = r'''
const vm = require('node:vm');
const assert = require('node:assert/strict');
let focused = null;
function element(dataset = {}, figures = []) {
  const classes = new Set();
  return {dataset, hidden:false, disabled:false, value:'all', listeners:{},
    classList:{toggle(name, enabled) {enabled ? classes.add(name) : classes.delete(name);}, contains(name) {return classes.has(name);}},
    setAttribute(name, value) {this[name] = value;}, focus() {focused = this;},
    addEventListener(name, fn) {this.listeners[name] = fn;},
    querySelectorAll() {return figures;}};
}
const tabs = ['participants','performance','trials','accuracy','switching','cross_modal','segments','motor'].map(page => element({page}));
tabs[0].classList.toggle('active', true);
const figures = [element({block:'base_audio'}), element({block:'bi_modal'})];
const trialSections = [element({run:'0'}, [figures[0]]), element({run:'1'}, [figures[1]])];
const sections = [...trialSections, element({run:'0'}), element({run:'1'})];
const byId = {'session-filter':element(), 'block-filter':element()};
tabs.forEach(tab => byId['page-' + tab.dataset.page] = element());
const document = {
 getElementById(id) {return byId[id];},
 querySelector() {return tabs.find(tab => tab.classList.contains('active'));},
 querySelectorAll(selector) {
  return {'[data-page]':tabs, '[data-run]':sections, 'figure[data-block]':figures,
          '#page-trials [data-run]':trialSections}[selector] || [];
 }
};
vm.runInNewContext(REPORT_SCRIPT, {document});
assert.equal(byId['session-filter'].disabled, true);
tabs[1].listeners.click();
assert.equal(byId['session-filter'].disabled, false);
assert.equal(byId['page-performance'].hidden, false);
assert.equal(byId['page-participants'].hidden, true);
byId['session-filter'].value = '1';
byId['session-filter'].listeners.change();
assert.equal(sections[0].hidden, true);
assert.equal(sections[1].hidden, false);
byId['block-filter'].value = 'base_audio';
byId['block-filter'].listeners.change();
assert.equal(figures[1].hidden, true);
assert.equal(trialSections[1].hidden, true);
assert.equal(sections[3].hidden, false);
byId['session-filter'].value = 'all';
byId['block-filter'].value = 'all';
byId['session-filter'].listeners.change();
assert.ok(sections.every(section => !section.hidden));
tabs[1].listeners.keydown({key:'ArrowRight', preventDefault() {}});
assert.equal(focused, tabs[2]);
assert.equal(byId['page-trials'].hidden, false);
'''
        result = subprocess.run([shutil.which("node"), "-"], input=harness.replace("REPORT_SCRIPT", json.dumps(script)),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

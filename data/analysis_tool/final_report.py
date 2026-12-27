"""Chart-led, offline HTML and Excel reports for the current task."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from data.analysis_tool.final_charts import BLOCK_NAMES, build_charts, escape, render_svg, session_rows
from experiment.core.types import MOTOR_BLOCKS

IDENTITY = ("participant_id", "session_id")
RESULTS = ("trials", "correct_trials", "accuracy_pct", "target_accuracy_pct", "target_trials", "target_correct_trials", "correct_rt_n", "mean_rt_ms",
           "median_rt_ms", "sd_rt_ms", "omissions", "wrong_or_extra", "early", "late",
           "other_errors", "correct_rt_excluded_n", "nontarget_trials", "nontarget_correct_trials",
           "nontarget_accuracy_pct")
TRIAL_COLUMNS = (
    *IDENTITY, "block", "trial_index", "phase_trial_index", "segment", "modality",
    "previous_modality", "transition", "cross_modal_condition", "target_letter",
    "visual_letter", "audio_letter", "target_present", "visual_target_present", "audio_target_present",
    "expected_response", "instructed_finger", "response_keys", "correct", "timing_class", "error_type",
    "rt_ms", "rt_eligible", "valid_rt_ms", "minimum_valid_rt_ms", "deadline_ms",
    "stim_onset_mono_s", "response_mono_s", "eeg_stimulus_code", "long_frame_count",
    "onset_slip_ms", "task_version", "protocol_revision",
)
TABLES = (
    ("Block Summary", "blocks", IDENTITY + ("block",) + RESULTS),
    ("Response Groups", "responses", IDENTITY + ("block", "trial_type") + RESULTS),
    ("RT Costs", "costs", IDENTITY + ("contrast", "first_rt_n", "first_median_ms", "second_rt_n", "second_median_ms", "cost_ms", "status")),
    ("Bimodal Transitions", "transitions", IDENTITY + ("transition", "trial_type") + RESULTS),
    ("Cross-modal Conditions", "cross_modal", IDENTITY + ("condition", "expected_response") + RESULTS),
    ("Segments", "segments", IDENTITY + ("block", "segment") + RESULTS),
    ("Motor Calibration", "motor", IDENTITY + ("block", "finger") + RESULTS
     + ("requested_valid_n", "saved_stop_reason", "premature_presses", "restarts")),
)
PAGES = (("performance", "Reaction time"), ("trials", "RT by trial"),
         ("accuracy", "Accuracy & errors"), ("switching", "Switching"),
         ("cross_modal", "Cross-modal"), ("segments", "Segments"), ("motor", "Motor"),
         ("quality", "Data Quality"))
LABELS = {
    "participant_id": "Participant", "session_id": "Session", "correct_rt_n": "RT n",
    "mean_rt_ms": "Mean RT (ms)", "median_rt_ms": "Median RT (ms)",
    "sd_rt_ms": "Sample SD (ms)", "accuracy_pct": "Accuracy (%)",
    "target_accuracy_pct": "Target accuracy (%)", "target_trials": "Target n", "target_correct_trials": "Correct targets",
    "nontarget_accuracy_pct": "Non-target accuracy (%)", "nontarget_trials": "Non-target n",
    "nontarget_correct_trials": "Correct non-targets",
    "correct_rt_excluded_n": "Correct RTs excluded", "wrong_or_extra": "Wrong / extra",
    "first_rt_n": "First RT n", "second_rt_n": "Second RT n",
    "first_median_ms": "First median (ms)", "second_median_ms": "Second median (ms)",
    "cost_ms": "Difference (ms)", "trials": "Trials", "correct_trials": "Correct",
    "trial_type": "Trial type", "block": "Task",
}


def label(key):
    return LABELS.get(key, key.replace("_", " ").capitalize())


def display(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return BLOCK_NAMES.get(str(value), str(value))


def _table(rows, columns, title):
    if not rows:
        return ""
    header = "".join(f'<th scope="col">{escape(label(c))}</th>' for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{escape(display(row.get(c)))}</td>" for c in columns) + "</tr>" for row in rows)
    return f'<details class="table-details"><summary>{escape(title)}</summary><div class="table-scroll"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div></details>'


def render_final_report(model, scope, *, charts=None):
    if charts is None:
        charts = build_charts(model)
    by_page = defaultdict(list)
    for chart in charts:
        by_page[chart["page"], chart["run_index"]].append(chart)
    sections, buttons = [], []
    run_options = '<option value="all">All selected sessions</option>' + "".join(
        f'<option value="{i}">{escape(run["participant_id"])} · {escape(run["session_id"])}</option>' for i, run in enumerate(model["runs"]))
    detail_columns = ("block", "trials", "accuracy_pct", "target_accuracy_pct", "target_trials", "correct_rt_n", "mean_rt_ms", "median_rt_ms", "sd_rt_ms")
    page_tables = {
        "performance": (("blocks", detail_columns, "RT results"),),
        "accuracy": (("blocks", ("block", "trials", "correct_trials", "accuracy_pct", "target_accuracy_pct", "target_trials", "target_correct_trials",
                                  "nontarget_accuracy_pct", "nontarget_trials", "nontarget_correct_trials"), "Accuracy results"),
                     ("responses", ("block", "trial_type", "trials", "correct_trials", "accuracy_pct"), "Target / non-target detail"),
                     ("blocks", ("block", "omissions", "wrong_or_extra", "early", "late", "other_errors"), "Error counts")),
        "switching": (("costs", TABLES[2][2][2:], "RT cost values and sample sizes"),
                      ("transitions", ("transition", "trial_type", "trials", "correct_rt_n", "median_rt_ms", "accuracy_pct", "target_accuracy_pct", "target_trials"), "Transition results")),
        "cross_modal": (("cross_modal", ("condition", "expected_response", "trials", "accuracy_pct", "target_accuracy_pct", "target_trials", "correct_rt_n", "mean_rt_ms", "median_rt_ms", "sd_rt_ms"), "Condition results"),),
        "segments": (("segments", ("block", "segment", "trials", "accuracy_pct", "target_accuracy_pct", "target_trials", "correct_rt_n", "mean_rt_ms", "median_rt_ms"), "Segment results"),),
        "motor": (("motor", ("block", "finger", "trials", "correct_rt_n", "requested_valid_n",
                            "saved_stop_reason", "median_rt_ms", "sd_rt_ms", "accuracy_pct",
                            "target_accuracy_pct", "target_trials", "premature_presses", "restarts"), "Motor results"),),
        "quality": (("quality", ("field", "value"), "Session quality records"),),
    }
    details = session_rows(model, {table for tables in page_tables.values() for table, _, _ in tables})
    pages = ((("participants", "Participants"),) if len(model["runs"]) > 1 else ()) + PAGES
    for page_index, (key, title) in enumerate(pages):
        buttons.append(f'<button id="tab-{key}" role="tab" aria-controls="page-{key}" aria-selected="{"true" if page_index == 0 else "false"}" data-page="{key}" class="{"active" if page_index == 0 else ""}">{escape(title)}</button>')
        groups = []
        for run_index, run in enumerate(model["runs"]):
            selected = by_page[key, run_index]
            if not selected and key != "quality":
                continue
            figures = []
            for chart in selected:
                block_attr = f' data-block="{chart["block"]}"' if chart["block"] else ""
                figures.append(f'<figure id="{chart["id"]}"{block_attr}><h3>{escape(chart["title"])}</h3><div class="chart-scroll">{render_svg(chart)}</div><figcaption>{escape(chart["note"])}</figcaption></figure>')
            tables = []
            for table_key, columns, table_title in page_tables.get(key, ()):
                rows = details[run_index][table_key]
                # Zero-trial cells remain available in Excel; keep the visible detail concise.
                if table_key not in {"costs", "quality"}:
                    rows = [r for r in rows if r.get("trials", 0)]
                if key == "performance":
                    rows = [r for r in rows if r["block"] not in MOTOR_BLOCKS]
                tables.append(_table(rows, columns, table_title))
            groups.append(f'<section class="run-section" data-run="{run_index}"><header class="run-heading"><h2>{escape(run["participant_id"])}</h2><span>{escape(run["session_id"])}</span></header><div class="chart-grid">{"".join(figures)}</div>{"".join(tables)}</section>')
        if key == "participants":
            figures = [f'<figure id="{chart["id"]}"><h3>{escape(chart["title"])}</h3><div class="chart-scroll">{render_svg(chart)}</div><figcaption>{escape(chart["note"])}</figcaption></figure>' for chart in by_page[key, None]]
            groups = [f'<section class="comparison-section"><div class="chart-grid">{"".join(figures)}</div></section>']
        block_filter = ""
        if key == "trials":
            options = "".join(f'<option value="{block}">{escape(name)}</option>' for block, name in BLOCK_NAMES.items())
            block_filter = f'<label class="block-filter">Task <select id="block-filter"><option value="all">All tasks</option>{options}</select></label>'
        sections.append(f'<div class="report-page" role="tabpanel" aria-labelledby="tab-{key}" id="page-{key}"{" hidden" if page_index else ""}>{block_filter}{"".join(groups) or "<p class=empty>No trials available.</p>"}</div>')
    warning_items = "".join(f"<li>{escape(w)}</li>" for w in model["warnings"])
    warnings = f'<details class="warnings"><summary>Data warnings ({len(model["warnings"])})</summary><ul>{warning_items}</ul></details>' if warning_items else ""
    participants = len({r["participant_id"] for r in model["runs"]})
    total_trials = sum(r["main_trials"] for r in model["runs"])
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CognitiveAVTest final analysis</title><style>
:root{{--ink:#243047;--muted:#657086;--bg:#f3f6fa;--blue:#315fbe}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 Arial,sans-serif}}
main{{max-width:1540px;margin:auto;padding:28px}}h1{{margin:0 0 6px;font-size:28px}}.sub{{color:var(--muted);margin:0}}
.topline{{display:flex;justify-content:space-between;gap:24px;flex-wrap:wrap;align-items:center}}
.counts{{display:flex;gap:22px;font-size:13px;color:var(--muted)}}.counts strong{{font-size:23px;color:var(--ink);margin-right:5px}}
.toolbar{{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin:24px 0 10px}}select{{padding:9px 12px;max-width:100%;font:inherit;color:var(--ink);border:1px solid #bcc7d8;border-radius:7px;background:white}}
.report-nav{{position:sticky;top:0;z-index:10;display:flex;gap:8px;flex-wrap:wrap;padding:12px 0;background:var(--bg)}}
button{{font:inherit;cursor:pointer}}.report-nav button{{border:1px solid #bcc7d8;border-radius:8px;background:white;color:var(--ink);padding:9px 14px;font-weight:600}}
.report-nav button.active{{background:var(--blue);color:white;border-color:var(--blue)}}button:focus-visible,select:focus-visible,summary:focus-visible{{outline:3px solid #c77b17;outline-offset:3px}}
[hidden]{{display:none!important}}.run-section{{margin:20px 0 35px}}.run-heading{{display:flex;gap:14px;align-items:baseline;flex-wrap:wrap;margin-bottom:12px}}h2{{font-size:21px;margin:0}}.run-heading span{{color:var(--muted);font-size:13px}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}}figure{{margin:0;background:white;border:1px solid #dfe5ee;border-radius:12px;padding:18px;box-shadow:0 2px 8px #2430470d;min-width:0}}
h3{{font-size:16px;margin:0 0 8px}}.chart-scroll{{overflow-x:auto}}svg{{width:100%;min-width:560px;height:auto;display:block}}svg text{{font-family:Arial,sans-serif}}svg text:not([fill]){{fill:var(--ink)}}figcaption{{font-size:12px;color:var(--muted);margin-top:10px;line-height:1.4}}
.table-details,.warnings{{background:white;border:1px solid #dfe5ee;border-radius:9px;margin-top:12px;padding:13px 16px}}summary{{cursor:pointer;font-weight:600;font-size:13px}}.table-scroll{{overflow:auto;margin-top:12px;max-height:450px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:9px 11px;border-bottom:1px solid #e5e9f0;text-align:left;white-space:nowrap}}th{{position:sticky;top:0;background:#f7f9fc}}#page-quality td{{white-space:normal;overflow-wrap:anywhere}}.warnings li{{overflow-wrap:anywhere;font-size:13px;margin:8px 0}}.block-filter{{display:flex;gap:12px;align-items:center;margin-top:14px}}
@media(max-width:1150px){{.chart-grid{{grid-template-columns:1fr}}main{{padding:18px}}}}@media print{{.report-nav,.toolbar,.block-filter{{display:none}}.report-page[hidden]{{display:block!important}}.chart-grid{{grid-template-columns:1fr}}figure{{break-inside:avoid}}.table-scroll{{max-height:none}}}}
</style></head><body><main><div class="topline"><div><h1>CognitiveAVTest</h1><p class="sub">{escape(scope)}</p></div>
<div class="counts"><span><strong>{participants}</strong>participants</span><span><strong>{len(model['runs'])}</strong>sessions</span><span><strong>{total_trials}</strong>main trials</span></div></div>
<div class="toolbar"><label for="session-filter">Session</label><select id="session-filter">{run_options}</select><span class="sub">{escape(datetime.now().astimezone().strftime('%Y-%m-%d %H:%M'))}</span></div>
{warnings}<nav class="report-nav" role="tablist" aria-label="Analysis topics">{''.join(buttons)}</nav>{''.join(sections)}
</main><script>
const sessionFilter = document.getElementById('session-filter');
const blockFilter = document.getElementById('block-filter');
function applyFilters() {{
  document.querySelectorAll('[data-run]').forEach(section => {{
    section.hidden = sessionFilter.value !== 'all' && section.dataset.run !== sessionFilter.value;
  }});
  document.querySelectorAll('figure[data-block]').forEach(figure => {{
    figure.hidden = blockFilter.value !== 'all' && figure.dataset.block !== blockFilter.value;
  }});
  document.querySelectorAll('#page-trials [data-run]').forEach(section => {{
    const matchingTask = Array.from(section.querySelectorAll('figure[data-block]')).some(figure => !figure.hidden);
    section.hidden = section.hidden || !matchingTask;
  }});
}}
sessionFilter.addEventListener('change', applyFilters);
blockFilter.addEventListener('change', applyFilters);
function showPage(button) {{
  sessionFilter.disabled = button.dataset.page === 'participants';
  document.querySelectorAll('[data-page]').forEach(tab => {{
    const active = tab === button;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', String(active));
    document.getElementById('page-' + tab.dataset.page).hidden = !active;
  }});
}}
document.querySelectorAll('[data-page]').forEach(button => {{
  button.addEventListener('click', () => showPage(button));
  button.addEventListener('keydown', event => {{
    const tabs = Array.from(document.querySelectorAll('[data-page]'));
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
      : (tabs.indexOf(button) + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    showPage(tabs[index]); tabs[index].focus();
  }});
}});
sessionFilter.disabled = document.querySelector('[data-page].active').dataset.page === 'participants';
</script></body></html>'''


def write_final_workbook(path: Path, model, scope, *, charts=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from data.analysis_tool.workbook_charts import add_workbook_charts

    workbook = Workbook()
    workbook.remove(workbook.active)

    def add_sheet(title, headers, records):
        sheet = workbook.create_sheet(title)
        sheet.append(list(headers))
        for row_number, record in enumerate(records, start=2):
            sheet.append(list(record))
            cells = next(sheet.iter_rows(min_row=row_number, max_row=row_number, max_col=len(headers)))
            for cell, header in zip(cells, headers):
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                elif isinstance(cell.value, float):
                    if header.endswith("_mono_s"):
                        cell.number_format = "0.000000"
                    elif header.endswith("_ms"):
                        cell.number_format = "0.000"
                    elif header.endswith("_pct"):
                        cell.number_format = "0.00"
        sheet.freeze_panes = "E2" if title == "RT by Trial" else "C2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="243047")
            cell.fill = PatternFill("solid", fgColor="E8EEF8")
        for index, column in enumerate(sheet.columns, 1):
            width = min(65, max(14, max(len(str(c.value or "")) for c in column) + 2))
            sheet.column_dimensions[get_column_letter(index)].width = width
        if title == "Data Quality":
            sheet.column_dimensions["D"].width = 80
            for row in sheet.iter_rows(min_row=2):
                row[3].alignment = Alignment(wrap_text=True, vertical="top")
                if len(str(row[3].value or "")) > 80:
                    sheet.row_dimensions[row[0].row].height = 45

    add_sheet("RT by Trial", TRIAL_COLUMNS, ([row.get(c) for c in TRIAL_COLUMNS] for row in model["trials"]))
    for title, key, columns in TABLES:
        add_sheet(title, columns, ([row.get(c) for c in columns] for row in model[key]))
    quality = [(r["participant_id"], r["session_id"], r["field"], r["value"]) for r in model["quality"]]
    quality.extend(("", "", "analysis_warning", warning) for warning in model["warnings"])
    add_sheet("Data Quality", (*IDENTITY, "field", "value"), quality)
    if model["eeg_onsets"]:
        columns = (*IDENTITY, "block", "trial_index", "eeg_code", "eeg_marker_sequence",
                   "stim_onset_mono_s", "eeg_request_mono_s")
        add_sheet("EEG Onsets", columns, ([row[key] for key in columns] for row in model["eeg_onsets"]))
    add_workbook_charts(workbook, model, build_charts(model) if charts is None else charts)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    workbook.close()

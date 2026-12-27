"""Command-line entry point for current-task descriptive analysis."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import sys
import webbrowser

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR.parents[1]) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR.parents[1]))

from data.analysis_tool.final_analysis import build_analysis, load_runs
from data.analysis_tool.final_charts import build_charts
from data.analysis_tool.final_report import render_final_report, write_final_workbook


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Simple descriptive analysis for the current final-v2 task only.")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--participant", nargs="+", action="extend",
                       help="One or more exact participant IDs; this option can also be repeated.")
    scope.add_argument("--all", action="store_true", help="Analyze all participants; keep sessions separate.")
    parser.add_argument("--session", action="append", help="Exact session_id; repeat for several sessions.")
    parser.add_argument("--raw-dir", type=Path, default=TOOL_DIR.parent / "raw")
    parser.add_argument("--output-dir", type=Path, default=TOOL_DIR / "reports")
    parser.add_argument("--excel-only", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    return parser.parse_args(argv)


def parse_selection(selection, participants):
    """Resolve IDs or menu numbers, retaining exact IDs such as '000'."""
    selection = selection.strip()
    if not selection:
        return None
    if selection in participants:
        return [selection]
    selected = []
    for token in filter(None, re.split(r"[,\u060c;\s]+", selection)):
        if token in participants:
            participant = token
        else:
            index = token.removeprefix("#")
            if not index.isdecimal():
                raise ValueError(f"Unknown participant selection '{token}'. Use listed IDs or numbers separated by spaces or commas.")
            number = int(index)
            if not 1 <= number <= len(participants):
                raise ValueError(f"Participant number '{token}' is out of range (1-{len(participants)}).")
            participant = participants[number - 1]
        if participant not in selected:
            selected.append(participant)
    if not selected:
        raise ValueError("No participants selected. Enter listed IDs or numbers, or press Enter for all.")
    return selected


def main(argv=None):
    args = parse_args(argv)
    try:
        runs, warnings = load_runs(args.raw_dir)
        participants = sorted({run["participant_id"] for run in runs})
        selected_ids = args.participant
        if not args.all and selected_ids is None and not args.excel_only and runs:
            print("\nCurrent-task participants (IDs read from CSV contents):")
            for index, value in enumerate(participants, 1):
                print(f"{index}. {value}")
            selected = input("Enter IDs or numbers separated by spaces/commas (e.g. 2,3,4), or press Enter for all: ")
            selected_ids = parse_selection(selected, participants)
        if selected_ids is not None:
            selected_ids = list(dict.fromkeys(selected_ids))
            unknown = [participant for participant in selected_ids if participant not in participants]
            if unknown:
                raise ValueError(f"Unknown participant ID(s): {', '.join(unknown)}. Available: {', '.join(participants)}")
            runs = [run for run in runs if run["participant_id"] in selected_ids]
        if args.session:
            runs = [run for run in runs if run["session_id"] in args.session]
        if not runs:
            for warning in warnings:
                print(f"Warning: {warning}")
            raise ValueError("No usable current-task main trials match this selection.")
        model = build_analysis(runs, warnings)
        if selected_ids is None:
            scope, token = "All current-task participants", "all"
        elif len(selected_ids) == 1:
            participant = selected_ids[0]
            scope = f"Participant {participant}"
            token = "".join(c if c.isalnum() or c in "-_" else "_" for c in participant)
        else:
            scope = f"Selected participants ({len(selected_ids)}): {', '.join(selected_ids)}"
            token = f"selected-{len(selected_ids)}-participants"
        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
        name = f"final-analysis-{token}-{stamp}"
        workbook = args.output_dir / "excel" / f"{name}.xlsx"
        charts = build_charts(model)
        write_final_workbook(workbook, model, scope, charts=charts)
        print(f"Workbook: {workbook.resolve()}")
        if not args.excel_only:
            report = args.output_dir / f"{name}.html"
            report.write_text(render_final_report(model, scope, charts=charts), encoding="utf-8")
            print(f"HTML report: {report.resolve()}")
            if not args.no_open:
                webbrowser.open(report.resolve().as_uri())
        print(f"Participants: {len({r['participant_id'] for r in runs})} | Sessions: {len(runs)} | Main trials: {sum(len(r['rows']) for r in runs)}")
        for warning in model["warnings"]:
            print(f"Warning: {warning}")
        return 0
    except (OSError, ValueError, ImportError, EOFError) as exc:
        print(f"Analysis failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAnalysis cancelled.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

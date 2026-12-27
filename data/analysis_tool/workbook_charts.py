"""Native Excel charts backed by the report's exact chart values."""
from __future__ import annotations

from collections import defaultdict


def add_workbook_charts(workbook, model, charts):
    from openpyxl.chart import BarChart, LineChart, Reference, ScatterChart, Series
    from openpyxl.chart.error_bar import ErrorBars
    from openpyxl.chart.data_source import NumDataSource, NumRef
    from openpyxl.utils import get_column_letter, quote_sheetname
    from openpyxl.styles import Font

    overview = workbook.create_sheet("Charts", 0)
    overview.append(["Reaction time by participant"])
    overview["A1"].font = Font(bold=True, size=16, color="243047")
    overview.sheet_view.showGridLines = False
    overview.column_dimensions["A"].width = 18
    data = workbook.create_sheet("Chart Data")
    data.sheet_state = "hidden"
    chart_columns = {sheet.title: sheet.max_column + 2 for sheet in workbook if sheet is not data}
    chart_columns["Charts"] = 1
    positions = defaultdict(int)
    row_cursor = 1

    def literal(cell, value):
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"

    for spec in charts:
        run = model["runs"][spec["run_index"]] if spec["run_index"] is not None else None
        title = f'{run["participant_id"]} · {spec["title"]}' if run else spec["title"]
        start = row_cursor
        literal(data.cell(start, 1), f'{run["session_id"]} · {spec["title"]}' if run else spec["title"])
        header = start + 1
        if spec["kind"] == "scatter":
            sheet = workbook["RT by Trial"]
            native = ScatterChart()
            native.x_axis.title = "Trial number"
            native.y_axis.title = "RT (ms)"
            native.scatterStyle = "marker"
            native.y_axis.scaling.min = 0
            from data.analysis_tool.final_charts import OUTCOME_COLORS
            series_names = [name for name in OUTCOME_COLORS if any(p["outcome"] == name and p["rt_ms"] is not None
                           and p["rt_ms"] >= 0 and name not in {"Correct no response", "Omission"} for p in spec["points"])]
            # A missing RT remains a blank; there is no zero-valued surrogate.
            for col, name in enumerate(["trial_index", *series_names, "Response deadline"], 1):
                literal(data.cell(header, col), name)
            for index, point in enumerate(spec["points"], header + 1):
                data.cell(index, 1, point["trial_index"])
                for col, name in enumerate(series_names, 2):
                    value = point["rt_ms"] if point["outcome"] == name and point["rt_ms"] is not None and point["rt_ms"] >= 0 else None
                    data.cell(index, col, value)
                data.cell(index, len(series_names) + 2, point["deadline_ms"])
            last = header + len(spec["points"])
            for col, name in enumerate([*series_names, "Response deadline"], 2):
                values = Reference(data, min_col=col, min_row=header + 1, max_row=last)
                trials = Reference(data, min_col=1, min_row=header + 1, max_row=last)
                series = Series(values, trials, title=name)
                color = OUTCOME_COLORS.get(name, "8390A4").lstrip("#")
                series.graphicalProperties.line.solidFill = color
                if name == "Response deadline":
                    series.graphicalProperties.line.prstDash = "dash"
                    series.marker.symbol = "none"
                else:
                    series.graphicalProperties.line.noFill = True
                    series.marker.symbol = "x" if name == "Omission" else "circle"
                    series.marker.size = 5
                    series.marker.graphicalProperties.solidFill = color
                    series.marker.graphicalProperties.line.solidFill = color
                native.series.append(series)
        else:
            destination = {"participants": "Charts", "performance": "Charts", "accuracy": "Response Groups",
                           "switching": "RT Costs", "cross_modal": "Cross-modal Conditions",
                           "segments": "Segments", "motor": "Motor Calibration"}[spec["page"]]
            if spec["title"] == "Errors by task":
                destination = "Block Summary"
            elif spec["title"] == "Bimodal transition RT":
                destination = "Bimodal Transitions"
            sheet = workbook[destination]
            native = LineChart() if spec["kind"] == "line" else BarChart()
            if isinstance(native, BarChart):
                native.type = "bar"
                if spec["kind"] == "stack":
                    native.grouping = "stacked"
                    native.overlap = 100
                else:
                    native.grouping = "clustered"
                    native.overlap = 0
            native.y_axis.title = spec["unit"]
            if spec["unit"] == "%":
                native.y_axis.scaling.min = 0
                native.y_axis.scaling.max = 100
            for col, value in enumerate(["Condition", *[s["name"] for s in spec["series"]]], 1):
                literal(data.cell(header, col), value)
            for index, category in enumerate(spec["labels"], header + 1):
                literal(data.cell(index, 1), category)
                for col, series in enumerate(spec["series"], 2):
                    data.cell(index, col, series["values"][index-header-1])
            last = header + len(spec["labels"])
            native.add_data(Reference(data, min_col=2, max_col=len(spec["series"])+1,
                                      min_row=header, max_row=last), titles_from_data=True)
            native.set_categories(Reference(data, min_col=1, min_row=header+1, max_row=last))
            for col, (series, source) in enumerate(zip(native.series, spec["series"]), len(spec["series"])+2):
                color = source["color"].lstrip("#")
                series.graphicalProperties.solidFill = color
                series.graphicalProperties.line.solidFill = color
                if isinstance(native, LineChart):
                    series.marker.symbol = "circle"
                    series.marker.size = 6
                    series.marker.graphicalProperties.solidFill = color
                    series.smooth = False
                if source.get("errors"):
                    for index, error in enumerate(source["errors"], header+1):
                        data.cell(index, col, error)
                    formula = f'{quote_sheetname(data.title)}!${get_column_letter(col)}${header+1}:${get_column_letter(col)}${last}'
                    source_ref = NumDataSource(numRef=NumRef(f=formula))
                    series.errBars = ErrorBars(errDir="x", errBarType="both", errValType="cust", plus=source_ref, minus=source_ref)
        native.title = title
        native.style = 13
        native.width, native.height = 21, 11
        native.display_blanks = "gap"
        native.legend.position = "b"
        # Put charts beside numerical tables and stack them without overlap.
        first_col = chart_columns[sheet.title]
        position = positions[sheet.title]
        anchor = f'{get_column_letter(first_col)}{3 + position * 25}'
        sheet.add_chart(native, anchor)
        positions[sheet.title] += 1
        row_cursor = last + 3
    workbook.active = 0

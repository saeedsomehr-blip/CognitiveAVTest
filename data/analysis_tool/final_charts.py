"""Chart data and self-contained SVG graphics shared by the report exporters."""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import math

BLOCK_NAMES = {"base_visual": "Visual baseline", "base_audio": "Auditory baseline",
               "bi_modal": "Bimodal", "cross_modal": "Cross-modal",
               "motor": "Visual target motor", "motor_nontarget": "Visual non-target motor",
               "motor_audio": "Auditory target motor", "motor_audio_nontarget": "Auditory non-target motor"}
COGNITIVE = ("base_visual", "base_audio", "bi_modal", "cross_modal")
BLUE, TEAL, RED, ORANGE, PURPLE, GRAY = "#315fbe", "#2a9d70", "#d94b4b", "#c77b17", "#8960b5", "#8390a4"
OUTCOME_COLORS = {"Correct target": BLUE, "Correct non-target": TEAL,
                  "Wrong / extra response": RED, "Early": ORANGE, "Late": PURPLE,
                  "Omission": RED, "Correct no response": GRAY, "Excluded correct RT": GRAY}


def escape(value):
    return html.escape(str(value), quote=True)


def fmt(value):
    return f"{value:,.1f}".rstrip("0").rstrip(".")


def _axis_limits(lower, upper):
    """Use readable tick intervals and retain zero for signed comparisons."""
    width = max(upper - lower, 1)
    magnitude = 10 ** math.floor(math.log10(width / 5))
    step = next(magnitude * factor for factor in (1, 2, 2.5, 5, 10) if magnitude * factor >= width / 5)
    lower = math.floor(lower / step) * step
    upper = math.ceil(upper / step) * step
    ticks = [lower + index * step for index in range(round((upper-lower)/step) + 1)]
    return lower, upper, ticks


def _series(name, rows, field, color=BLUE, count="correct_rt_n", error=None):
    return dict(name=name, color=color, values=[r.get(field) for r in rows],
                counts=[r.get(count) for r in rows] if count else [],
                errors=[r.get(error) for r in rows] if error else [])


def session_rows(model, tables):
    """Group once by both identifiers, preserving run order and row order."""
    grouped = defaultdict(lambda: defaultdict(list))
    for table in tables:
        for row in model[table]:
            grouped[row["participant_id"], row["session_id"]][table].append(row)
    return [grouped[run["participant_id"], run["session_id"]] for run in model["runs"]]


def build_charts(model):
    """Keep every chart's values tied to one participant/session."""
    charts = []
    sessions = session_rows(model, ("blocks", "responses", "trials", "transitions",
                                    "costs", "cross_modal", "segments", "motor"))
    block_maps = []
    for run_index, records in enumerate(sessions):
        def add(page, title, labels, series, *, unit="ms", kind="bar", note="", points=None, block=None, run_index=run_index):
            charts.append(dict(id=f"chart-{len(charts)}", run_index=run_index, page=page, title=title,
                               labels=labels, series=series, unit=unit, kind=kind, note=note,
                               points=points or [], block=block))

        blocks = {row["block"]: row for row in records["blocks"]}
        block_maps.append(blocks)
        cognitive = [blocks[b] for b in COGNITIVE if b in blocks]
        labels = [BLOCK_NAMES[r["block"]] for r in cognitive]
        if cognitive:
            add("performance", "Median reaction time", labels,
                [_series("Correct responses", cognitive, "median_rt_ms")], note="Correct responses; n = RT sample size.")
            add("performance", "Mean RT and variability", labels,
                [_series("Mean RT", cognitive, "mean_rt_ms", error="sd_rt_ms")],
                note="Whiskers show ±1 sample SD; no whisker for n < 2.")
            add("accuracy", "Accuracy by task", labels,
                [_series("All trials", cognitive, "accuracy_pct", count="trials"),
                 _series("Target trials", cognitive, "target_accuracy_pct", TEAL, "target_trials")],
                unit="%", note="Target accuracy uses target trials only; correct withholding is excluded. n = trials in each denominator.")
            responses = records["responses"]
            series = []
            for trial_type, color in (("target", BLUE), ("non-target", TEAL)):
                cells = [next((r for r in responses if r["block"] == b["block"] and r["trial_type"] == trial_type), {}) for b in cognitive]
                series.append(_series(trial_type.capitalize(), cells, "accuracy_pct", color, "trials"))
            add("accuracy", "Target and non-target accuracy", labels, series, unit="%", note="n = trials in each response group.")
        observed = list(blocks.values())
        if observed:
            add("accuracy", "Errors by task", [BLOCK_NAMES[r["block"]] for r in observed],
                [_series(name, observed, key, color, None) for key, name, color in (
                    ("omissions", "Omission", GRAY), ("wrong_or_extra", "Wrong / extra", RED),
                    ("early", "Early", ORANGE), ("late", "Late", PURPLE), ("other_errors", "Other", BLUE))],
                unit="errors", kind="stack", note="Each incorrect trial appears in one category.")
        trials = defaultdict(list)
        for row in records["trials"]:
            trials[row["block"]].append(row)
        for block in BLOCK_NAMES:
            points = sorted(trials[block], key=lambda row: row["trial_index"])
            if points:
                add("trials", f"Reaction time by trial · {BLOCK_NAMES[block]}", [], [], kind="scatter", points=points, block=block,
                    note="Hover for trial details. Errors are diagnostic; trials without RT appear in the separate bottom lane.")
        if "bi_modal" in blocks:
            transitions = records["transitions"]
            order = ("visual_to_visual", "audio_to_visual", "audio_to_audio", "visual_to_audio")
            names = ["Visual repeat", "Switch to visual", "Auditory repeat", "Switch to auditory"]
            series = []
            for trial_type, color in (("target", BLUE), ("non-target", TEAL)):
                cells = [next((r for r in transitions if r["transition"] == t and r["trial_type"] == trial_type), {}) for t in order]
                series.append(_series(trial_type.capitalize(), cells, "median_rt_ms", color))
            add("switching", "Bimodal transition RT", names, series, note="Correct-response medians; n shown per cell. Segment starts excluded.")
        costs = records["costs"]
        if any(b in blocks for b in COGNITIVE):
            for cells, names, title in (
                (costs[:2], ["Visual switch cost", "Auditory switch cost"], "Switch costs"),
                (costs[2:], ["Switch to visual − baseline", "Switch to auditory − baseline", "Cross-modal − visual baseline", "Cross-modal − auditory baseline"], "Baseline differences"),
            ):
                series = _series("Median difference", cells, "cost_ms", count=None)
                series["notes"] = [f"n={r['first_rt_n']} / {r['second_rt_n']}; {r['status']}" for r in cells]
                add("switching", title, names, [series], note="Correct targets only. Positive = slower than the comparison; n shows both cells.")
        if "cross_modal" in blocks:
            cross = records["cross_modal"]
            labels = ["Both targets", "Visual target only", "Auditory target only", "Neither target"]
            add("cross_modal", "Cross-modal reaction time", labels, [_series("Correct responses", cross, "median_rt_ms")], note="Median RT; n = correct-response RTs.")
            add("cross_modal", "Cross-modal accuracy", labels, [_series("All trials", cross, "accuracy_pct", TEAL, "trials")], unit="%", note="n = trials in each condition.")
        segments = records["segments"]
        if any(b in blocks for b in ("bi_modal", "cross_modal")):
            for field, title, unit, count in (("median_rt_ms", "Reaction time across segments", "ms", "correct_rt_n"),
                                              ("accuracy_pct", "Accuracy across segments", "%", "trials"),
                                              ("target_accuracy_pct", "Target accuracy across segments", "%", "target_trials")):
                series = []
                for block, color in (("bi_modal", BLUE), ("cross_modal", TEAL)):
                    cells = [next((r for r in segments if r["block"] == block and r["segment"] == str(s)), {}) for s in (1, 2, 3)]
                    series.append(_series(BLOCK_NAMES[block], cells, field, color, count))
                add("segments", title, ["Segment 1", "Segment 2", "Segment 3"], series, kind="line", unit=unit,
                    note="Recorded segments; gaps indicate missing values. Hover points for n.")
        motor = records["motor"]
        if motor:
            labels = [BLOCK_NAMES[r["block"]] for r in motor]
            add("motor", "Motor reaction time", labels, [_series("Median", motor, "median_rt_ms"), _series("Mean", motor, "mean_rt_ms", TEAL)], note="Correct motor responses; n shown for each block.")
            add("motor", "Motor accuracy", labels, [_series("All attempts", motor, "accuracy_pct", TEAL, "trials")], unit="%", note="n = completed main attempts.")
    if len(model["runs"]) > 1:
        comparison = []
        labels = []
        counts = Counter(run["participant_id"] for run in model["runs"])
        for run in model["runs"]:
            repeated = counts[run["participant_id"]] > 1
            labels.append(run["participant_id"] + (f' / {run["session_id"]}' if repeated else ""))
        by_block = {b: [blocks.get(b, {}) for blocks in block_maps] for b in COGNITIVE}
        for field, title, unit, count in (("median_rt_ms", "Reaction time by participant", "ms", "correct_rt_n"),
                                          ("accuracy_pct", "Accuracy by participant", "%", "trials"),
                                          ("target_accuracy_pct", "Target accuracy by participant", "%", "target_trials")):
            series = [_series(BLOCK_NAMES[b], by_block[b], field, color, count)
                      for b, color in zip(COGNITIVE, (BLUE, TEAL, PURPLE, ORANGE))]
            comparison.append(dict(id=f"compare-{field}", run_index=None, page="participants", title=title,
                labels=labels, series=series, unit=unit, kind="bar", points=[], block=None,
                note="Each bar represents one session; n shown per cell."))
        costs = []
        groups = [session["costs"] for session in sessions]
        for index, (name, color) in enumerate((("Visual switch", BLUE), ("Auditory switch", TEAL))):
            series = _series(name, [group[index] for group in groups], "cost_ms", color, None)
            series["notes"] = [f'n={group[index]["first_rt_n"]} / {group[index]["second_rt_n"]}; {group[index]["status"]}' for group in groups]
            costs.append(series)
        comparison.insert(1, dict(id="compare-costs", run_index=None, page="participants", title="Switch costs by participant",
            labels=labels, series=costs, unit="ms", kind="bar", points=[], block=None,
            note="Correct targets only; n shows both cells. Missing costs have no bar."))
        charts = comparison + charts
    return charts


def _text(x, y, value, **attrs):
    attributes = " ".join(f'{key.replace("_", "-")}="{escape(value)}"' for key, value in attrs.items())
    return f'<text x="{x:.2f}" y="{y:.2f}" {attributes}>{escape(value)}</text>'


def _line(x1, y1, x2, y2, **attrs):
    attributes = " ".join(f'{key.replace("_", "-")}="{escape(value)}"' for key, value in attrs.items())
    return f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" {attributes}/>'


def _root(chart, height, parts):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {height}" role="img" aria-label="{escape(chart["title"])}"><title>{escape(chart["title"])}</title><g font-family="Arial,sans-serif" fill="#243047">{"".join(parts)}</g></svg>'


def _legend(series, y=26):
    parts, x = [], 20
    for item in series:
        parts.append(f'<rect x="{x}" y="{y-9}" width="10" height="10" rx="2" fill="{item["color"]}"/>')
        parts.append(_text(x + 16, y, item["name"], font_size=12))
        x += 28 + len(item["name"]) * 6.8
    return parts


def bar_svg(chart):
    labels, series = chart["labels"], chart["series"]
    stacked = chart["kind"] == "stack"
    count = len(series)
    row_height = 42 if stacked else max(44, 27 * count + 10)
    height = 100 + len(labels) * row_height
    left = min(275, max(165, 8 * max(map(len, labels), default=0)))
    right, top, bottom = 620, 65, height - 35
    values = [v for s in series for v in s["values"] if v is not None]
    upper = max(values or [1])
    lower = min([0, *values])
    if stacked:
        upper = max([sum(s["values"][i] or 0 for s in series) for i in range(len(labels))] or [1])
    else:
        upper = max([v + ((s.get("errors") or [0] * len(labels))[i] or 0)
                     for s in series for i, v in enumerate(s["values"]) if v is not None] or [1])
        lower = min([lower, *[v - ((s.get("errors") or [0] * len(labels))[i] or 0)
                              for s in series for i, v in enumerate(s["values"]) if v is not None]])
    if chart["unit"] == "%":
        lower, upper = 0, 100
        ticks = [0, 25, 50, 75, 100]
    elif chart["unit"] == "errors":
        lower, upper = 0, max(4, math.ceil(upper / 4) * 4)
        ticks = list(range(0, int(upper)+1, max(1, int(upper)//4)))
    else:
        upper = upper * 1.12 if upper > 0 else 1
        lower = lower * 1.12 if lower < 0 else 0
        lower, upper, ticks = _axis_limits(lower, upper)
    scale = lambda value: left + (value - lower) / (upper - lower) * (right - left)
    parts = _legend(series)
    for value in ticks:
        x = scale(value)
        parts += [_line(x, top - 12, x, bottom, stroke="#e5e9f0"), _text(x, height - 12, fmt(value), text_anchor="middle", font_size=11)]
    parts.append(_line(scale(0), top - 12, scale(0), bottom, stroke="#9aa5b5"))
    for index, label in enumerate(labels):
        y = top + index * row_height
        parts.append(_text(left - 12, y + (row_height - 10) / 2, label, text_anchor="end", dominant_baseline="middle", font_size=12))
        running = 0
        for offset, item in enumerate(series):
            value = item["values"][index]
            cy = y + 7 if stacked else y + offset * 27 + 8
            if value is None:
                parts.append(_text(left + 5, cy + 4, "No data", fill=GRAY, font_size=11))
                continue
            start, end = (scale(running), scale(running + value)) if stacked else (scale(0), scale(value))
            tooltip = f'{label} · {item["name"]}: {fmt(value)} {chart["unit"]}'
            suffix = ""
            if item.get("counts") and item["counts"][index] is not None:
                suffix = f'n={item["counts"][index]}'
            if item.get("notes"):
                suffix = item["notes"][index]
            if suffix:
                tooltip += f"; {suffix}"
            color = TEAL if value < 0 and len(series) == 1 else item["color"]
            parts.append(f'<rect x="{min(start,end):.2f}" y="{cy-7:.2f}" width="{abs(end-start):.2f}" height="15" rx="2" fill="{color}"><title>{escape(tooltip)}</title></rect>')
            error = item.get("errors", [])
            if error and error[index] is not None:
                lo, hi = scale(value - error[index]), scale(value + error[index])
                parts.extend([_line(lo, cy, hi, cy, stroke="#243047", stroke_width=1.5),
                              _line(lo, cy-4, lo, cy+4, stroke="#243047"), _line(hi, cy-4, hi, cy+4, stroke="#243047")])
            if not stacked:
                parts.append(_text(632, cy + 4, fmt(value) + ("%" if chart["unit"] == "%" else ""), font_size=12, font_weight=600))
                if suffix:
                    # Cell counts are visible, with the full status in the tooltip.
                    parts.append(_text(632, cy + 15, suffix.split(";")[0], font_size=10, fill=GRAY))
            running += value
        if stacked:
            parts.append(_text(max(scale(running) + 8, left + 8), y + 11, fmt(running), font_size=12))
    parts.append(_text((left + right) / 2, height - 1, chart["unit"], text_anchor="middle", font_size=11, fill=GRAY))
    return _root(chart, height, parts)


def line_svg(chart):
    height, left, right, top, bottom = 310, 65, 695, 65, 250
    values = [v for s in chart["series"] for v in s["values"] if v is not None]
    maximum = 100 if chart["unit"] == "%" else max(values or [1]) * 1.18
    maximum = maximum or 1
    _, maximum, ticks = _axis_limits(0, maximum)
    x = lambda index: left + index * (right-left) / max(1, len(chart["labels"])-1)
    y = lambda value: bottom - value / maximum * (bottom-top)
    parts = _legend(chart["series"])
    for value in ticks:
        parts += [_line(left, y(value), right, y(value), stroke="#e5e9f0"), _text(left-10, y(value)+4, fmt(value), text_anchor="end", font_size=11)]
    for index, label in enumerate(chart["labels"]):
        parts.append(_text(x(index), bottom+26, label, text_anchor="middle", font_size=12))
    for series in chart["series"]:
        previous = None
        for index, value in enumerate(series["values"]):
            if value is None:
                previous = None
                continue
            if previous is not None:
                parts.append(_line(x(previous), y(series["values"][previous]), x(index), y(value), stroke=series["color"], stroke_width=2))
            n = series["counts"][index]
            tooltip = f'{series["name"]}, {chart["labels"][index]}: {fmt(value)} {chart["unit"]}; n={n}'
            parts.append(f'<circle cx="{x(index):.2f}" cy="{y(value):.2f}" r="5" fill="{series["color"]}"><title>{escape(tooltip)}</title></circle>')
            # Offset the two series' labels to keep equal-valued points readable.
            present = [s for s in chart["series"] if s["values"][index] is not None]
            ranked = sorted(present, key=lambda s: s["values"][index])
            offset = 20 if len(ranked) > 1 and series is ranked[0] else -12
            parts.append(_text(x(index), y(value)+offset, fmt(value), text_anchor="middle", font_size=11, fill=series["color"]))
            previous = index
    parts.append(_text(12, 51, chart["unit"], font_size=11, fill=GRAY))
    return _root(chart, height, parts)


def scatter_svg(chart):
    points = chart["points"]
    left, right, top, bottom, height = 65, 720, 75, 285, 395
    first, last = min(p["trial_index"] for p in points), max(p["trial_index"] for p in points)
    x = lambda value: left + (value-first) / max(1, last-first) * (right-left)
    observed = [p["rt_ms"] for p in points if p["rt_ms"] is not None and p["rt_ms"] >= 0]
    maximum = max([1, *observed, *[p["deadline_ms"] for p in points]]) * 1.08
    _, maximum, ticks = _axis_limits(0, maximum)
    y = lambda value: bottom - value / maximum * (bottom-top)
    outcomes = [name for name in OUTCOME_COLORS if any(p["outcome"] == name for p in points)]
    # Wrap legends independently of the plot to preserve space at small widths.
    parts = []
    for index in range(0, len(outcomes), 3):
        parts.extend(_legend([dict(name=name, color=OUTCOME_COLORS[name]) for name in outcomes[index:index+3]], 20+index//3*19))
    parts.append(_text(left, 65, "RT (ms)", font_size=11, fill=GRAY))
    for value in ticks:
        parts += [_line(left, y(value), right, y(value), stroke="#e5e9f0"), _text(left-10, y(value)+4, fmt(value), text_anchor="end", font_size=11)]
    ticks = sorted({round(first + (last-first)*i/4) for i in range(5)})
    for trial in ticks:
        parts.append(_text(x(trial), bottom+23, trial, text_anchor="middle", font_size=11))
    previous = None
    for point in points:
        if previous is not None:
            parts.append(_line(x(previous["trial_index"]), y(previous["deadline_ms"]), x(point["trial_index"]), y(point["deadline_ms"]), stroke=GRAY, stroke_dasharray="5 4"))
        if previous is None or previous["segment"] != point["segment"]:
            if point["segment"]:
                parts.append(_line(x(point["trial_index"]), top, x(point["trial_index"]), bottom, stroke="#bcc7d8", stroke_dasharray="3 4"))
                parts.append(_text(x(point["trial_index"])+5, top+12, f'S{point["segment"]:g}', font_size=11, fill=GRAY))
        previous = point
    if len(points) == 1:
        parts.append(_line(left, y(points[0]["deadline_ms"]), right, y(points[0]["deadline_ms"]), stroke=GRAY, stroke_dasharray="5 4"))
    parts.append(_text(right, 64, "Dashed line: response deadline", text_anchor="end", font_size=11, fill=GRAY))
    parts.append(_line(left, 333, right, 333, stroke="#e5e9f0"))
    parts.append(_text(left-10, 337, "No RT", text_anchor="end", font_size=11, fill=GRAY))
    for point in points:
        rt = point["rt_ms"]
        no_rt = rt is None or rt < 0 or point["outcome"] in {"Correct no response", "Omission"}
        cy = 333 if no_rt else y(rt)
        color = OUTCOME_COLORS[point["outcome"]]
        tooltip = (f'Trial {point["trial_index"]}: {point["outcome"]}; '
                   + ("no RT" if no_rt else f"RT {fmt(rt)} ms")
                   + f'; expected {point["expected_response"]}; observed {point["response_keys"] or "none"}')
        if point["outcome"] == "Omission":
            cx = x(point["trial_index"])
            parts.append(f'<path d="M{cx-4:.2f},{cy-4} L{cx+4:.2f},{cy+4} M{cx-4:.2f},{cy+4} L{cx+4:.2f},{cy-4}" stroke="{color}" stroke-width="2"><title>{escape(tooltip)}</title></path>')
        else:
            fill = "white" if point["outcome"] in {"Correct no response", "Excluded correct RT"} else color
            parts.append(f'<circle cx="{x(point["trial_index"]):.2f}" cy="{cy:.2f}" r="4" fill="{fill}" stroke="{color}" stroke-width="1.5"><title>{escape(tooltip)}</title></circle>')
    parts.append(_text((left+right)/2, height-17, "Trial number", text_anchor="middle", font_size=12))
    return _root(chart, height, parts)


def render_svg(chart):
    if chart["kind"] == "scatter":
        return scatter_svg(chart)
    if chart["kind"] == "line":
        return line_svg(chart)
    return bar_svg(chart)

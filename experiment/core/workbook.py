"""Essential final-protocol report and dependency-free XLSX serialization."""
from __future__ import annotations
import csv
import math
from pathlib import Path
from typing import Any, Dict, List
from xml.sax.saxutils import escape
import zipfile
from .trial_phase import is_warmup_row


def write_summary_report_workbook(
    *,
    raw_csv_path: str | Path,
    info_rows: List[Dict[str, Any]],
    out_xlsx_path: str | Path,
    event_csv_path: str | Path | None = None,
    warmup_csv_path: str | Path | None = None,
    saved_rows: list[dict] | None = None,
    saved_warmup_rows: list[dict] | None = None,
) -> Path:
    """
    Build a therapist-oriented summary workbook directly from raw trial data.
    """
    src = Path(raw_csv_path)
    dst = Path(out_xlsx_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    if saved_rows is None:
        with open(src, "r", encoding="utf-8", newline="") as f:
            saved_rows = list(csv.DictReader(f))
    rows = saved_rows
    warmup_rows = [row for row in rows if is_warmup_row(row)]
    rows = [row for row in rows if not is_warmup_row(row)]
    if saved_warmup_rows is not None:
        warmup_rows.extend(saved_warmup_rows)
    elif warmup_csv_path is not None and Path(warmup_csv_path).exists():
        with open(warmup_csv_path, "r", encoding="utf-8", newline="") as f:
            warmup_rows.extend(csv.DictReader(f))

    from .final_report import final_summary_sheets
    _write_simple_xlsx(out_path=dst, sheets=final_summary_sheets(rows, info_rows, warmup_rows), formatted=True)
    return dst


def _col_letter(idx_1based: int) -> str:
    letters = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters

def _sheet_xml(rows: List[List[Any]], merge_ranges: List[str] | None = None, *, formatted=False) -> str:
    row_xml_parts: List[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cell_parts: List[str] = []
        for c_idx, val in enumerate(row, start=1):
            coord = f"{_col_letter(c_idx)}{r_idx}"
            text = escape(str("" if val is None else val))
            style = ' s="1"' if formatted and r_idx == 1 else ""
            if formatted and isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                cell_parts.append(f'<c r="{coord}"{style}><v>{val}</v></c>')
            else:
                cell_parts.append(f'<c r="{coord}" t="inlineStr"{style}><is><t>{text}</t></is></c>')
        height = (' ht="32" customHeight="1"' if r_idx == 1 else ' ht="19" customHeight="1"') if formatted else ""
        row_xml_parts.append(f'<row r="{r_idx}"{height}>{"".join(cell_parts)}</row>')
    rows_xml = "".join(row_xml_parts)
    merge_xml = ""
    if merge_ranges:
        merge_xml = (
            f'<mergeCells count="{len(merge_ranges)}">'
            + "".join(f'<mergeCell ref="{escape(cell_range)}"/>' for cell_range in merge_ranges)
            + "</mergeCells>"
        )
    layout = ""
    filters = ""
    if formatted:
        ncols = max((len(row) for row in rows), default=1)
        panes = '<pane xSplit="1" ySplit="1" topLeftCell="B2" activePane="bottomRight" state="frozen"/>' if ncols > 2 else ""
        layout = f'<sheetViews><sheetView workbookViewId="0" showGridLines="0">{panes}</sheetView></sheetViews><cols>'
        for index in range(ncols):
            longest = max((len(str(row[index] or "")) for row in rows if index < len(row)), default=8)
            width = min(max(longest + 2, 12), 92 if ncols == 2 else 42)
            layout += f'<col min="{index+1}" max="{index+1}" width="{width}" customWidth="1"/>'
        layout += '</cols>'
        if ncols > 2 and len(rows) > 1:
            filters = f'<autoFilter ref="A1:{_col_letter(ncols)}{len(rows)}"/>'
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{layout}<sheetData>{rows_xml}</sheetData>{filters}{merge_xml}"
        "</worksheet>"
    )

def _workbook_xml(sheet_names: List[str]) -> str:
    parts = []
    for i, name in enumerate(sheet_names, start=1):
        safe_name = escape(name)
        parts.append(
            f'<sheet name="{safe_name}" sheetId="{i}" r:id="rId{i}"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{''.join(parts)}</sheets>"
        "</workbook>"
    )

def _write_simple_xlsx(out_path: Path, sheets: List[tuple], *, formatted=False) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + "</Types>"
    )
    rels_root = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        '<Relationship Id="rId3" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" '
        'Target="docProps/app.xml"/>'
        "</Relationships>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + f'<Relationship Id="rId{len(sheets)+1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        + "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="1"><xf xfId="0"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )
    if formatted:
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2"><font><sz val="11"/><name val="Arial"/></font>'
            '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Arial"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF334155"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
            '<cellXfs count="2"><xf xfId="0" applyAlignment="1"><alignment vertical="center"/></xf>'
            '<xf xfId="0" fontId="1" fillId="2" applyFont="1" applyFill="1" applyAlignment="1">'
            '<alignment horizontal="center" vertical="center" wrapText="1"/></xf></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
        )
    app_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        "<Application>Python</Application>"
        "</Properties>"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:creator>CognitiveAVTest</dc:creator>"
        "</cp:coreProperties>"
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_root)
        zf.writestr("xl/workbook.xml", _workbook_xml([s[0] for s in sheets]))
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("docProps/app.xml", app_xml)
        zf.writestr("docProps/core.xml", core_xml)
        for i, sheet in enumerate(sheets, start=1):
            table = sheet[1]
            merge_ranges = sheet[2] if len(sheet) > 2 else None
            zf.writestr(
                f"xl/worksheets/sheet{i}.xml",
                _sheet_xml(table, merge_ranges, formatted=formatted),
            )

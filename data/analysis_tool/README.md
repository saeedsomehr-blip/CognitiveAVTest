# Analyzing CognitiveAVTest sessions

[Experiment overview](../../README.md) ? [Data dictionary](../../EXPORT_SCHEMA.md) ? [EEG markers](../../EEG_TRIGGER_CODES.md)

The analysis tool reads completed trial records and produces an offline HTML report and an Excel workbook. Each participant-session pair stays separate, even when a participant returns for another visit.

## Run the analysis

On Windows, double-click `run_analysis.cmd` to choose participants. Press Enter to include everyone, or enter a list such as `P001,P003`. Numeric IDs take precedence over menu numbers. Use `#2` to select the second menu entry.

For command-line use, run from the repository root with Python 3.10 or later. The Windows launcher installs openpyxl if missing. The analysis itself runs locally without PsychoPy or Excel.

```powershell
python -m pip install "openpyxl>=3.1,<4"
python data/analysis_tool/analyze.py --all --no-open
python data/analysis_tool/analyze.py --participant P001 P003 --excel-only
```

Use `--session` with an exact session ID to narrow the selection. For a copied dataset, point `--raw-dir` at its `raw` folder and keep the sibling `events` folder for EEG matching. Set `--output-dir` to choose a different report location.

The default HTML location is `data/analysis_tool/reports/`. Workbooks are in its `excel/` subfolder. The tool opens source files read-only.

## What to check first

1. **Data Quality.** Check completion, storage warnings, block coverage, refresh measurement, long frames and EEG status. A partial run can have usable trials. Seeing all block names does not establish that the planned trial counts were reached.
2. **RT by Trial.** Look for gaps, errors and changes across segments. The HTML plots distinguish missing RTs from fast responses. The workbook contains one filterable row per completed main trial.
3. **Condition counts.** Inspect the number of eligible RTs on each side of a comparison. The report flags a comparison as sparse when either median rests on one RT, and leaves it blank if either sample is empty.

The importer searches for `*-raw.csv` recursively. Identical session copies count once. Check warnings for conflicting copies, malformed files and unsupported revisions. Practice rows never enter the main results.

## How the measures are calculated

**Accuracy** divides correct trials by all completed trials in the group. **Target accuracy** restricts both counts to trials with `target_present=1`. On cross-modal trials that means both letters match the target. Correct withholding contributes to overall baseline accuracy but supplies no RT. Percentages use a 0?100 scale.

**RT summaries** include correct, required Left or Right responses with valid timing, no anticipatory press and a finite positive RT. The stored minimum and deadline are checked with a 0.0005 ms allowance for CSV rounding. No further outlier cutoff is applied. Sample SD is blank for fewer than two observations.

**Switch costs** use correct target RTs only. Each label describes the preceding modality followed by the current one. The first trial of each segment has no preceding modality within that segment.

| Measure | Median to start with | Median to subtract |
| --- | --- | --- |
| Visual switch cost | Audio ? visual | Visual ? visual |
| Auditory switch cost | Visual ? audio | Audio ? audio |
| Visual baseline difference | Audio ? visual | Visual baseline |
| Auditory baseline difference | Visual ? audio | Auditory baseline |
| Cross-modal vs. visual | Both targets | Visual baseline |
| Cross-modal vs. auditory | Both targets | Auditory baseline |

A positive switch cost means participants responded more slowly after a modality change. Baseline comparisons also differ in response demands, so they cannot isolate interference. Motor RT is never subtracted. These are descriptive estimates for each session.

## EEG and earlier recordings

**EEG Onsets** appears when the tool can match main-trial markers to software onsets. Check the sequence numbers against the amplifier recording before extracting epochs. A match in the software log does not confirm that an amplifier received a pulse.

The [revision table](final_analysis.py) covers eight recording revisions from version 2 through version 8. Review warnings before comparing sessions collected with different masks, response rules, finger mappings or marker policies. Missing historical fields stay blank.

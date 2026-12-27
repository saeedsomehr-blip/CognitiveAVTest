# EEG marker reference

[Experiment overview](README.md) | [Trial and event fields](EXPORT_SCHEMA.md)

The table shows the default codes in [config_user.yaml](config/config_user.yaml).
Check the saved session settings before decoding a recording. The same
stimulus codes appear in practice and main trials. Use the event file for
the corresponding phase.

Each send writes two bytes in order, the marker value followed by zero.
For example, a visual baseline target sends `[20, 0]`. A subsequent valid
Left press sends `[60, 0]`. The default serial rate is 9,600 baud.

| Code | Meaning |
|---:|---|
| 10 | Visual target motor stimulus onset |
| 11 | Visual non-target motor stimulus onset |
| 12 | Auditory target motor stimulus onset |
| 13 | Auditory non-target motor stimulus onset |
| 20 | Visual baseline target |
| 21 | Visual baseline non-target |
| 30 | Auditory baseline target |
| 31 | Auditory baseline non-target |
| 40 | Bimodal visual target |
| 41 | Bimodal visual non-target |
| 42 | Bimodal auditory target |
| 43 | Bimodal auditory non-target |
| 50 | Cross-modal both targets |
| 51 | Cross-modal visual target only |
| 52 | Cross-modal auditory target only |
| 53 | Cross-modal neither target |
| 60 | First in-window response, Left |
| 61 | First in-window response, Right |
| 0 | Reset byte following each marker |

## Which presses send a marker?

From version 8.0.0, codes 60 and 61 follow the first scored arrow press.
The minimum RT is inclusive and the deadline is exclusive. A wrong choice
or false alarm inside that interval sends a marker. An early first response
still determines scoring, so a later correction cannot send a marker.
Unscored foreperiod presses, repeats, extra keys and late presses send none.
A cognitive response can belong to the preceding trial until the next onset.

## Timing and verification

The PTB keyboard reader checks for a first response between frame polls,
requesting a 1 ms wait between checks. OS scheduling, keyboard delivery and
serial latency affect actual timing. Data Quality records `response_reader`
as `ptb_worker`, `frame` (other keyboard backend), `frame_fallback` (background
read failure), or `off` (no response markers). Check raw events and validate
the physical response-to-marker delay before response-locked analysis.

Auditory motor markers are sent on the flip used as the software onset
reference. Physical sound onset depends on the playback device.
Version 7.0.0 requires PTB for EEG and schedules playback before the flip.
On response marker rows, `response_dispatch_delay_ms` measures the time
from the timestamped key press to the software send request. Serial
transmission and EEG acquisition occur afterward. **Data Quality** records the maximum successful serial write time and any send error.

## Matching events to trials

From version 5.1.0, each stimulus event includes the software onset it was
sent for and its sequence among successfully queued markers, including any
intervening response markers. A stimulus marker is tagged `included` when it
matches the scored attempt, `aborted` for an earlier attempt, or `unscored`
when the attempt has no confirmed score. All marker events are retained.
The analysis workbook's **EEG Onsets** sheet rechecks the match for completed
main trials. The practice event CSV supplies the phase for practice markers.
Software timestamps and sequence numbers represent the sending side.


Older recordings may use 40 and 41 for visual and auditory stimuli regardless
of target status. Confirm the original mapping before combining datasets.

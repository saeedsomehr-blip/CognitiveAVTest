"""Map response events to the existing raw event CSV schema."""
from __future__ import annotations
from datetime import datetime
from typing import Sequence
from .eeg_trigger import TriggerRecord
from .types import Trial, Response, EventLog


def response_event_rows(
    *, trial: Trial, resp: Response, events: Sequence[EventLog] | None = None
) -> list[dict]:
    expected_keys = trial.meta.get("expected_response_keys")
    if expected_keys is None:
        expected_keys = ["enter"] if trial.expect_enter else []
    expected_response = "+".join(expected_keys) if expected_keys else "none"
    rows = []
    for event in resp.events if events is None else events:
        event_time = event.datetime_iso
        if event_time is None and event.wall_s is not None:
            event_time = datetime.fromtimestamp(event.wall_s).isoformat(timespec="milliseconds")
        row = {
            "block": trial.block.value,
            "trial_index": trial.trial_index,
            "isi_s": trial.meta.get("isi_s"),
            "event_type": event.event_type,
            "event_datetime": event_time.split("T", 1)[-1] if event_time else None,
            "event_mono_s": event.mono_s,
            "rt_ms": round(event.rt_s * 1000.0, 3) if event.rt_s is not None else None,
            "key": event.key,
            "visual_present": int(trial.visual_present),
            "visual_letter": trial.visual_value,
            "audio_present": int(trial.audio_present),
            "audio_letter": trial.audio_value,
            "target_letter": trial.meta.get("target_letter"),
            "target_expected": int(trial.expect_enter),
            "expected_response": expected_response,
            "eeg_epoch_status": "",
            "eeg_marker_sequence": event.eeg_marker_sequence,
            "matched_stim_onset_mono_s": "",
            "phase_trial_index": trial.meta.get("phase_trial_index"),
            "event_wall_epoch_s": event.wall_s,
            "response_dispatch_delay_ms": event.response_dispatch_delay_ms,
        }
        rows.append(row)
    return rows


def trigger_event_rows(
    trial: Trial, records: list[TriggerRecord], response: Response | None, *, scored: bool,
) -> list[dict]:
    """Mark the trigger tied to the final software onset without removing raw events."""
    final_onset = response.stim_onset_mono_s if response is not None else None
    rows = response_event_rows(
        trial=trial, resp=Response(),
        events=[
            EventLog("eeg_trigger",
                     mono_s=record.mono_s, wall_s=record.wall_s, rt_s=0.0, key=str(record.code))
            for record in records
        ],
    )
    for row, record in zip(rows, records):
        onset = record.stimulus_onset_s
        if scored and onset is not None and onset == final_onset:
            status = "included"
        elif onset is not None and final_onset is not None and onset < final_onset:
            status = "aborted"
        else:
            status = "unscored"
        row["eeg_epoch_status"] = status
        row["eeg_marker_sequence"] = record.sequence
        row["matched_stim_onset_mono_s"] = onset
    return rows

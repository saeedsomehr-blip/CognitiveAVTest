"""Device-independent descriptive calculations for supported task revisions."""
from __future__ import annotations

from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path

from experiment.core.final_metrics import number, summarize_trials, valid_rt_ms
from experiment.core.trial_phase import is_warmup_row as is_practice
from experiment.core.types import FINAL_BLOCKS, FINAL_PROTOCOL_REVISION, MOTOR_BLOCKS, RESPONSE_FINGERS, BlockId
from experiment.core.final_report import data_quality_metrics

CURRENT_REVISION = FINAL_PROTOCOL_REVISION
V7_REVISION = "final_v7_mask16_ptb_eeg"
V6_REVISION = "final_v6_fullscreen_visual_mask"
CENTERED_MASK_REVISION = "final_v5_preloaded_masks_eeg_epochs"
PREVIOUS_REVISION = "final_v2_short_motor_correct_key_random_bimodal_static_mask"
AUDIO_ALIGNMENT_REVISION = "final_v3_auditory_motor_aligned_audio"
FINGER_MAPPING_REVISION = "final_v4_correct_finger_mapping"
FIRST_PRESS_REVISION = "final_v5_first_press"
AUDITORY_MOTOR = (BlockId.MOTOR_AUDIO.value, BlockId.MOTOR_AUDIO_NONTARGET.value)
BLOCKS_BY_REVISION = {
    CURRENT_REVISION: FINAL_BLOCKS,
    V7_REVISION: FINAL_BLOCKS,
    V6_REVISION: FINAL_BLOCKS,
    CENTERED_MASK_REVISION: FINAL_BLOCKS,
    AUDIO_ALIGNMENT_REVISION: FINAL_BLOCKS,
    FINGER_MAPPING_REVISION: FINAL_BLOCKS,
    FIRST_PRESS_REVISION: FINAL_BLOCKS,
    PREVIOUS_REVISION: tuple(block for block in FINAL_BLOCKS if block not in AUDITORY_MOTOR),
}
TRANSITIONS = ("start", "visual_to_visual", "audio_to_visual", "audio_to_audio", "visual_to_audio")
CONDITIONS = ("both_targets", "visual_target_only", "audio_target_only", "neither_target")
REQUIRED = {
    "participant_id", "session_id", "final_protocol", "protocol_revision", "block",
    "trial_index", "segment", "modality", "target_present", "expected_response",
    "correct", "timing_class", "error_type", "rt_ms", "response_keys",
    "transition", "cross_modal_condition", "minimum_valid_rt_s", "response_deadline_s",
}


def valid_rt(row):
    return None if is_practice(row) else valid_rt_ms(row)


def summarize(rows):
    return summarize_trials([row for row in rows if not is_practice(row)])


def _validate(rows):
    seen = set()
    for row in rows:
        index = number(row["trial_index"])
        if not row["participant_id"] or not row["session_id"]:
            raise ValueError("missing participant/session identity")
        if index is None or index < 1 or not index.is_integer():
            raise ValueError("invalid trial_index")
        block = row["block"]
        if block not in BLOCKS_BY_REVISION[row["protocol_revision"]]:
            raise ValueError(f"unsupported block {row['block']!r}")
        identity = (row["participant_id"], row["session_id"], row["block"], int(index))
        if identity in seen:
            raise ValueError(f"duplicate trial {identity}")
        seen.add(identity)
        if row["correct"] not in {"0", "1"} or row["target_present"] not in {"0", "1"}:
            raise ValueError("correct and target_present must be 0 or 1")
        if row.get("phase", "main") not in {"", "main"}:
            raise ValueError("unknown trial phase")
        minimum, deadline = number(row["minimum_valid_rt_s"]), number(row["response_deadline_s"])
        if minimum is None or deadline is None or minimum < 0 or deadline <= minimum:
            raise ValueError("invalid recorded RT limits")
        target = row["target_present"] == "1"
        expected = "left" if target else ("none" if row["block"] in {"base_visual", "base_audio"} else "right")
        if row["expected_response"] != expected:
            raise ValueError("response mapping does not match the current task")
        if block in MOTOR_BLOCKS:
            motor_target = block in {BlockId.MOTOR, BlockId.MOTOR_AUDIO}
            if target != motor_target:
                raise ValueError("motor target status does not match its block")
            if block in AUDITORY_MOTOR and row["modality"] != "audio":
                raise ValueError("auditory motor block has a non-auditory trial")
        if row["timing_class"] not in {"valid", "early", "late", "no_response"}:
            raise ValueError("unknown timing_class")
        if row["error_type"] not in {"correct", "early", "late", "commission", "omission"}:
            raise ValueError("unknown error_type")
        if (row["correct"] == "1") != (row["error_type"] == "correct"):
            raise ValueError("contradictory saved correctness/error_type")
        if row["correct"] == "1" and row["response_keys"] != ("" if expected == "none" else expected):
            raise ValueError("correct trial has contradictory response keys")
        if row["block"] in {"bi_modal", "cross_modal"} and row["segment"] not in {"1", "2", "3"}:
            raise ValueError("missing/invalid mixed-task segment")
        if row["block"] == "bi_modal":
            if row["modality"] not in {"visual", "audio"} or row["transition"] not in TRANSITIONS:
                raise ValueError("invalid bimodal modality/transition")
            if row["transition"] != "start" and not row["transition"].endswith("_to_" + row["modality"]):
                raise ValueError("transition disagrees with current modality")
        if row["block"] == "cross_modal":
            if row["cross_modal_condition"] not in CONDITIONS or (row["cross_modal_condition"] == "both_targets") != target:
                raise ValueError("invalid cross-modal condition/target status")


def _metadata(path, participant, session, warnings):
    sidecar = path.with_name(path.name.removesuffix("-raw.csv") + "-session.json")
    if not sidecar.exists():
        return {}
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        context = metadata.get("session", {})
        if context.get("participant_id") != participant or context.get("session_id") != session:
            raise ValueError("session metadata identity does not match CSV")
        if not isinstance(metadata.get("run", {}), dict) or not isinstance(metadata.get("motor_calibration", {}), dict):
            raise ValueError("invalid metadata sections")
        if any(not isinstance(state, dict) for state in metadata.get("motor_calibration", {}).values()):
            raise ValueError("invalid motor calibration state")
        return metadata
    except (OSError, ValueError, AttributeError, UnicodeError) as exc:
        warnings.append(f"Ignored metadata {sidecar.name}: {exc}")
        return {}


def load_runs(raw_dir):
    """Read flat and participant-folder exports without modifying source files."""
    runs, warnings, conflicts = {}, [], set()
    for path in sorted(Path(raw_dir).rglob("*-raw.csv")):
        try:
            with path.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, strict=True)
                fields = reader.fieldnames or []
                source = list(reader)
            if not source:
                warnings.append(f"Skipped empty CSV: {path}")
                continue
            current = [row for row in source if row.get("final_protocol") == "final_v2"
                       and row.get("protocol_revision") in BLOCKS_BY_REVISION]
            if len(current) != len(source):
                warnings.append(f"Excluded {len(source) - len(current)} unsupported/older-task rows: {path}")
            current = [row for row in current if not is_practice(row)]
            if not current:
                continue
            missing = REQUIRED - set(fields)
            if missing or len(fields) != len(set(fields)):
                raise ValueError(f"invalid schema; missing columns: {', '.join(sorted(missing)) or 'none'}")
            if any(None in row or any(value is None for value in row.values()) for row in current):
                raise ValueError("malformed CSV row length")
            _validate(current)
            groups = defaultdict(list)
            for row in current:
                groups[(row["participant_id"], row["session_id"])].append(row)
            for key, rows in groups.items():
                if len({row["protocol_revision"] for row in rows}) != 1:
                    conflicts.add(key)
                    warnings.append(f"Excluded mixed protocol revisions in session {key}: {path}")
                    continue
                digest = hashlib.sha256()
                for row in sorted(rows, key=lambda item: (item["block"], int(float(item["trial_index"])))):
                    digest.update(json.dumps(row, sort_keys=True).encode("utf-8") + b"\n")
                signature = digest.digest()
                if key in runs:
                    if signature == runs[key]["_signature"]:
                        warnings.append(f"Skipped identical duplicate session copy: {path}")
                    else:
                        conflicts.add(key)
                        warnings.append(f"Excluded conflicting copies of session {key}: {runs[key]['file']} and {path}")
                    continue
                runs[key] = dict(participant_id=key[0], session_id=key[1], file=str(path.resolve()),
                                 rows=rows, _signature=signature,
                                 metadata=_metadata(path, *key, warnings))
        except (OSError, ValueError, csv.Error, UnicodeError) as exc:
            warnings.append(f"Skipped unusable CSV {path}: {exc}")
    return [run for key, run in sorted(runs.items()) if key not in conflicts], warnings


def _cost(identity, contrast, first, second, kind):
    a, b = summarize(first), summarize(second)
    available = bool(a["correct_rt_n"] and b["correct_rt_n"])
    return dict(identity, contrast=contrast, kind=kind,
                first_rt_n=a["correct_rt_n"], first_median_ms=a["median_rt_ms"],
                second_rt_n=b["correct_rt_n"], second_median_ms=b["median_rt_ms"],
                cost_ms=a["median_rt_ms"] - b["median_rt_ms"] if available else None,
                status="unavailable" if not available else "sparse (one RT in a cell)" if min(a["correct_rt_n"], b["correct_rt_n"]) == 1 else "descriptive")


def _matched_eeg_onsets(run, rows, warnings):
    """Check the software onset and code against the scored main-trial CSV."""
    raw = Path(run["file"])
    root = next((parent for parent in raw.parents if parent.name == "raw"), None)
    event_name = raw.name.removesuffix("-raw.csv") + "-events.csv"
    paths = [raw.with_name(event_name)]
    if root is not None:
        paths.insert(0, root.parent / "events" / raw.parent.relative_to(root) / event_name)
    artifacts = run.get("metadata", {}).get("artifacts", {})
    if isinstance(artifacts, dict) and isinstance(artifacts.get("events"), str) and artifacts["events"]:
        paths.append(Path(artifacts["events"]))
    path = next((candidate for candidate in paths if candidate.is_file()), None)
    if path is None:
        return []

    accepted = {
        (row["block"], int(float(row["trial_index"]))):
            (number(row.get("stim_onset_mono_s")), number(row.get("eeg_stimulus_code")))
        for row in rows
    }
    matched = defaultdict(list)
    mismatches = 0
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for event in csv.DictReader(file, strict=True):
                if (event.get("event_type") != "eeg_trigger"
                        or event.get("eeg_epoch_status") != "included" or is_practice(event)):
                    continue
                if any(event.get(key) != run[key] for key in ("participant_id", "session_id")):
                    continue
                trial = event.get("block"), number(event.get("trial_index"))
                onset = number(event.get("matched_stim_onset_mono_s"))
                code = number(event.get("key"))
                request = number(event.get("event_mono_s"))
                sequence = number(event.get("eeg_marker_sequence"))
                if (None in (onset, code, request, sequence) or request < onset
                        or not code.is_integer() or not 1 <= code <= 255
                        or not sequence.is_integer() or sequence < 1
                        or accepted.get(trial) != (onset, code)):
                    mismatches += 1
                    continue
                matched[trial].append(dict(
                    participant_id=run["participant_id"], session_id=run["session_id"],
                    block=trial[0], trial_index=int(trial[1]), eeg_code=int(code),
                    eeg_marker_sequence=int(sequence), stim_onset_mono_s=onset,
                    eeg_request_mono_s=request,
                ))
    except (OSError, UnicodeError, csv.Error) as exc:
        warnings.append(f"Could not check EEG onsets in {path.name}: {exc}")
        return []
    duplicates = sum(len(group) for group in matched.values() if len(group) > 1)
    if mismatches or duplicates:
        warnings.append(f"{path.name}: excluded {mismatches} unmatched and {duplicates} ambiguous EEG onsets.")
    return sorted((group[0] for group in matched.values() if len(group) == 1),
                  key=lambda row: row["eeg_marker_sequence"])


def build_analysis(runs, warnings=()):
    model = {name: [] for name in ("runs", "blocks", "responses", "transitions", "cross_modal", "segments", "motor", "costs", "trials", "quality", "eeg_onsets")}
    model["warnings"] = list(warnings)
    for run in runs:
        rows = [row for row in run["rows"] if not is_practice(row)]
        eeg_onsets = _matched_eeg_onsets(run, rows, model["warnings"])
        model["eeg_onsets"].extend(eeg_onsets)
        identity = {key: run[key] for key in ("participant_id", "session_id")}
        info = run.get("metadata", {}).get("run", {})
        version = (rows[0].get("task_version") if rows else None) or info.get("task_version")
        for row in rows:
            accepted_rt = valid_rt(row)
            if accepted_rt is not None:
                outcome = "Correct target" if row["target_present"] == "1" else "Correct non-target"
            elif row["correct"] == "1":
                outcome = "Correct no response" if row["expected_response"] == "none" else "Excluded correct RT"
            elif row["timing_class"] in {"early", "late"}:
                outcome = row["timing_class"].capitalize()
            elif row["error_type"] == "omission":
                outcome = "Omission"
            else:
                outcome = "Wrong / extra response"
            model["trials"].append(dict(identity, block=row["block"],
                trial_index=int(float(row["trial_index"])), segment=number(row.get("segment")),
                rt_ms=number(row["rt_ms"]), valid_rt_ms=accepted_rt, outcome=outcome,
                target_present=int(row["target_present"]), expected_response=row["expected_response"],
                response_keys=row["response_keys"],
                deadline_ms=1000 * float(row["response_deadline_s"]),
                task_version=row.get("task_version") or version,
                protocol_revision=row["protocol_revision"],
                rt_eligible=int(accepted_rt is not None), correct=int(row["correct"]),
                minimum_valid_rt_ms=1000 * float(row["minimum_valid_rt_s"]),
                **{key: row.get(key) or None for key in
                   ("modality", "previous_modality", "transition", "cross_modal_condition",
                    "target_letter", "visual_letter", "audio_letter", "instructed_finger",
                    "timing_class", "error_type")},
                **{key: number(row.get(key)) for key in
                   ("phase_trial_index", "visual_target_present", "audio_target_present",
                    "stim_onset_mono_s", "response_mono_s", "eeg_stimulus_code", "long_frame_count",
                    "onset_slip_ms")}))
        revision = rows[0]["protocol_revision"] if rows else CURRENT_REVISION
        groups = {block: [] for block in BLOCKS_BY_REVISION[revision]}
        for row in rows:
            groups[row["block"]].append(row)
        missing = [block for block, group in groups.items() if not group]
        mixed_coverage = all({r["segment"] for r in groups[b]} == {"1", "2", "3"} for b in ("bi_modal", "cross_modal"))
        coverage = "all blocks and mixed segments observed" if not missing and mixed_coverage else "partial observed coverage"
        completion = info.get("completion_status") or "unknown (no saved completion)"
        info = {**info, "protocol_revision": revision, "task_version": version,
                "completion_status": completion}
        quality = data_quality_metrics(rows, info)
        quality["main_eeg_onsets_matched"] = len(eeg_onsets)
        quality["observed_coverage"] = coverage
        for field, value in quality.items():
            model["quality"].append(dict(identity, field=field, value=value))
        if missing or not mixed_coverage:
            model["warnings"].append(f"{run['session_id']}: partial coverage; missing blocks: {', '.join(missing) or 'none'}; all six mixed segments present: {mixed_coverage}.")
        model["runs"].append(dict(identity, file=run["file"], revision=revision,
                                  main_trials=len(rows), saved_completion=completion, observed_coverage=coverage))
        for block, group in groups.items():
            if not group:
                continue
            result = summarize(group)
            model["blocks"].append(dict(identity, block=block, **result))
            if result["correct_rt_excluded_n"]:
                model["warnings"].append(f"{run['session_id']} / {block}: {result['correct_rt_excluded_n']} scored-correct responses excluded from RT statistics (invalid/unavailable RT or timing).")
            for target in ("1", "0"):
                subset = [r for r in group if r["target_present"] == target]
                if subset:
                    model["responses"].append(dict(identity, block=block, trial_type="target" if target == "1" else "non-target", **summarize(subset)))
            if block in MOTOR_BLOCKS:
                state = run.get("metadata", {}).get("motor_calibration", {}).get(block, {})
                key = group[0]["expected_response"]
                historical_fingers = {"left": "middle", "right": "index"}
                fingers = (RESPONSE_FINGERS
                           if revision in {CURRENT_REVISION, V7_REVISION, V6_REVISION, CENTERED_MASK_REVISION,
                                           FIRST_PRESS_REVISION, FINGER_MAPPING_REVISION}
                           else historical_fingers)
                finger = fingers[key]
                model["motor"].append(dict(identity, block=block, finger=group[0].get("instructed_finger") or finger,
                                            **result, saved_stop_reason=state.get("reason", "unknown"),
                                            requested_valid_n=state.get("target_valid_trials"),
                                            premature_presses=sum(number(r.get("premature_keypress_count")) or 0 for r in group),
                                            restarts=sum(number(r.get("premature_restart_count")) or 0 for r in group)))
        for block in ("bi_modal", "cross_modal"):
            for segment in ("1", "2", "3"):
                group = [r for r in groups[block] if r["segment"] == segment]
                model["segments"].append(dict(identity, block=block, segment=segment, **summarize(group)))
        transition_targets = {}
        for transition in TRANSITIONS:
            for target in ("1", "0"):
                group = [r for r in groups["bi_modal"] if r["transition"] == transition and r["target_present"] == target]
                if target == "1":
                    transition_targets[transition] = group
                model["transitions"].append(dict(identity, transition=transition, trial_type="target" if target == "1" else "non-target", **summarize(group)))
        for condition in CONDITIONS:
            group = [r for r in groups["cross_modal"] if r["cross_modal_condition"] == condition]
            model["cross_modal"].append(dict(identity, condition=condition, expected_response="left" if condition == "both_targets" else "right", **summarize(group)))
        av, vv = transition_targets["audio_to_visual"], transition_targets["visual_to_visual"]
        va, aa = transition_targets["visual_to_audio"], transition_targets["audio_to_audio"]
        visual, audio, cross = (
            [r for r in groups[block] if r["target_present"] == "1"]
            for block in ("base_visual", "base_audio", "cross_modal")
        )
        for name, first, second, kind in (
            ("Visual switch: audio_to_visual - visual_to_visual", av, vv, "switch cost"),
            ("Auditory switch: visual_to_audio - audio_to_audio", va, aa, "switch cost"),
            ("audio_to_visual - visual baseline", av, visual, "cross-task difference"),
            ("visual_to_audio - auditory baseline", va, audio, "cross-task difference"),
            ("Cross-modal both_targets - visual baseline", cross, visual, "cross-task difference"),
            ("Cross-modal both_targets - auditory baseline", cross, audio, "cross-task difference"),
        ):
            model["costs"].append(_cost(identity, name, first, second, kind))
    if len({run["revision"] for run in model["runs"]}) > 1:
        model["warnings"].append(
            "Selected sessions span task revisions. Visual mask size, scoring, finger instructions and auditory onset timing can differ."
        )
    return model

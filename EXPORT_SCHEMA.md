# Data dictionary

[Experiment overview](README.md) | [Analysis guide](data/analysis_tool/README.md) | [EEG markers](EEG_TRIGGER_CODES.md)

The session JSON identifies export schema 2. Use `task_version` and
`protocol_revision` to distinguish implementations within this schema.
A session contains many trials, and each trial can have several events.
Keep IDs as text when importing CSVs to preserve leading zeros.

## Raw records

- `data/raw/{participant}/Run-...-raw.csv`: all completed main trial records.
- `data/raw/{participant}/Run-...-warmup.csv`: practice trial records, when enabled.
- `data/events/{participant}/Run-...-events.csv` and `-warmup-events.csv`:
  individual key events, premature/extra presses, display events and EEG markers.
- `data/raw/{participant}/Run-...-session.json`: session identity, seed, completion
  status, current settings, audio backend, EEG status, file locations, and full
  independent calibration results for all four motor blocks. Saved before Excel
  export so a workbook failure cannot discard session settings.

CSV records preserve block, trial, segment, modality, letters, target status,
expected and observed responses, scoring, reaction time, response deadline,
fixation/blank/stimulus timestamps, and audio/display timing diagnostics.
The CSVs use UTF-8 and comma delimiters. Import `participant_id` as text in
Excel to preserve leading zeros. The analysis workbook already stores IDs as text.

## Joining and interpreting records

| Field | Meaning |
|---|---|
| `task_version`, `protocol_revision` | Software version and protocol identifier in both trial and event CSVs |
| `phase_trial_index` | Trial order starting from 1 within each session phase. Join trials to events using `participant_id`, `session_id`, `phase` and `phase_trial_index`. Multiple events and motor attempts can share one trial index. For historical files, match the same phase using `block` and `trial_index`. |
| `visual_target_present`, `audio_target_present` | Presence of the target letter in each presented modality. Blank means that modality was absent. `target_present` remains the task-defined target flag. |
| `rt_eligible` | 1 when the trial qualifies for RT statistics within its phase. Main and practice analyses use their own rows. |
| `planned_stim_onset_mono_s`, `response_mono_s` | Scheduled software onset and first scored key-down time on the monotonic clock. |
| `event_mono_s`, `event_wall_epoch_s` | Monotonic event time in seconds and Unix epoch timestamp in seconds. Sort by the monotonic time to reconstruct event order within a session. |
| `block` | Visual motor blocks use `motor` and `motor_nontarget`. Auditory motor blocks use `motor_audio` and `motor_audio_nontarget`. |
| `instructed_finger` | From version 4.0.0, index for Left Arrow, middle for Right Arrow, and blank for trials that require no response |
| `eeg_stimulus_code` | Configured stimulus marker; events record actual marker sends |
| `eeg_epoch_status` | In the event CSV, whether a stimulus marker belongs to the scored attempt (`included`), an earlier attempt (`aborted`), or an unconfirmed attempt (`unscored`) |
| `eeg_marker_sequence`, `matched_stim_onset_mono_s` | Marker sequence records software send order for stimulus and response markers since version 5.2.0. The matched onset applies to stimulus attempts. |
| `session_seed`, `foreperiod_seed` | Reproduce trial generation and randomized blank delays |
| `refresh_hz`, `minimum_valid_rt_s` | Display rate and scoring threshold |
| `transition`, `previous_modality` | Actual bimodal transitions; no fixed switch quotas |
| `visual_mask_kind`, `visual_mask_seed` | Full-screen TV-static texture (`static_noise_fullscreen` since 6.0.0) and its reproducible seed |
| `visual_mask_grid`, `visual_mask_contrast` | Texture settings for trials with a scheduled mask |
| `visual_mask_size_scale` | Historical centered-mask scale. Blank for the full-screen mask. |
| `audio_flip_delta_ms` | Software flip time minus scheduled PTB playback time in milliseconds. Positive means the flip was later. Blank without a comparable timestamp. |
| `audio_flip_status` | `review` for an absolute difference of at least half a frame, otherwise `within_half_frame`. `unavailable` means missing timing information, `unscheduled` indicates SoundDevice, and visual-only trials are blank. |
| `visual_mask_frames` | Scheduled complete mask frames |
| `visual_mask_onset_mono_s`, `visual_mask_offset_mono_s` | Measured display-flip times |
| `actual_visual_mask_duration_ms` | Measured mask exposure, including delayed flips |

`stim_duration_s` is the planned cognitive or visual motor exposure. For
auditory motor trials it is the WAV duration capped at the response timeout.
In auditory motor trials, `stim_offset_mono_s` marks the trial-end flip.
`actual_stim_duration_ms` estimates playback duration from the onset-to-end
interval and the planned playback limit. Acoustic onset and offset require
hardware measurements.
`rt_ms` describes the first Left or Right press after onset, including first
presses classified as early or late. `response_keys` and `response_count`
describe the scored press. Additional presses remain in the event CSV and
cannot change the first-press score.
The event CSV reports `response_dispatch_delay_ms` on response markers with
a clock-relative key timestamp. It excludes serial transmission. The audio
comparison uses software timestamps and cannot measure acoustic latency.
These diagnostics do not change scoring or automatically exclude trials.

The mask duration is measured from software display flips, not a photodiode.

## Session workbook

The task saves a workbook in `data/summary/{participant}/` after the session. The standalone analysis creates a separate workbook for the sessions you select.

| Sheet | Content |
|---|---|
| Summary | Identity, version, revision, timing settings, motor sample sizes, and baseline/shift metrics |
| Data Quality | Completion and storage status, expected and saved CSV row counts, audio backend, stimulus font, EEG status, and timing diagnostics |
| Block Summary | One row per completed block, including each motor block |
| Bimodal Transitions | Observed modality/transition/target groups and their results |
| Cross-modal Conditions | Both targets, visual only, audio only, and neither target |
| Warmup Summary | Practice aggregates, separate from main results |

Condition and practice sheets are included only when they contain trials.
Block Summary and Warmup Summary include trial and correct counts, target and
non-target accuracy with their denominators, valid RT counts, and errors by type.
`correct_rt_excluded_n` counts scored-correct trials that required a response
and had an unavailable or ineligible RT.

Condition sheets contain the same trial/accuracy/RT results, with the condition
identifiers instead of block-level error counts. Bimodal transition counts are
observations, never assumed quotas.

Accuracy uses all completed trials in the relevant group. RT statistics use
correct, valid trials with a required Left/Right response; they exclude errors,
early/late responses, and correct no-response trials. `correct_response_rt_n`
shows the RT sample size. Sample SD is blank for fewer than two observations.
Percentages are numbers on a 0-100 scale. Missing RTs and unavailable costs
remain blank, not zero. Late counts use `timing_class`. The existing
`wrong_or_extra_responses` column counts scored commission errors. Extra
keypresses are recorded separately in the raw trial and event CSVs.

Shift costs and baseline differences use eligible correct target RTs. The
Summary lists each contributing median alongside its `_rt_n` sample size.
Cross-modal baseline differences describe the observed tasks. The established
`cross_modal_interference_vs_*` field names remain available for analysis scripts.
Practice trials never contribute to main metrics or motor calibration.
Motor stop reasons distinguish `sample_complete`, `insufficient_valid_trials`,
`interrupted`, and `not_started`. Requested and obtained sample sizes appear
separately. A wrong first key remains an error even if the correct key is then
pressed to dismiss the stimulus. Both presses are retained in the event data.
All summaries are calculated from saved main rows, including trials saved
before an interruption.

For the comparison formulas, input checks and supported recording revisions,
see the [analysis guide](data/analysis_tool/README.md).

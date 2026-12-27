# CognitiveAVTest

How much longer does it take to recognize a visual target when the previous letter was spoken instead of shown on screen?

CognitiveAVTest is a PsychoPy experiment for studying this question in both directions. It measures reaction time (RT) and accuracy as participants switch between reading and listening. A second task asks them to judge a visual and a spoken letter together. The software runs with or without EEG and includes an offline analysis tool.

**Version 8.0.0** ? [Motor blocks](MOTOR_PROTOCOL.md) ? [EEG markers](EEG_TRIGGER_CODES.md) ? [Data dictionary](EXPORT_SCHEMA.md) ? [Analysis guide](data/analysis_tool/README.md)

## What participants do

The default target is **B**. The other letters are A, N, U, X, Y and Z. Participants use the index finger for Left Arrow and the middle finger for Right Arrow.

| Stage | What happens on each trial | Response | Default length |
| --- | --- | --- | --- |
| Simple reaction time | A single letter appears or plays. The response is known in advance. | Left in target blocks, Right in non-target blocks | Four blocks, each ending at 10 valid responses or 15 attempts |
| Visual and auditory baselines | One letter arrives in the same modality throughout the block. | Left for B, otherwise withhold | 5 trials per modality |
| Bimodal | The computer independently chooses whether to show or speak one letter. | Left for B, Right for any other letter | 3 segments of 10 trials |
| Cross-modal | A visual and a spoken letter are scheduled together. | Left only if both are B, otherwise Right | 3 segments of 10 trials |

The two mixed tasks alternate, starting with bimodal. The distinction matters when participants see **B**. In a visual baseline, they press Left. In a cross-modal trial, they also need to hear B. Hearing X instead makes Right the correct response.

Practice precedes each motor and baseline block and the first segment of each mixed task. Practice data are saved separately.

## Run a demonstration

Use a dedicated Python 3.10 environment with PsychoPy support. Run these commands from the repository root in PowerShell.

```powershell
python -m pip install -r requirements.txt
```

Open [config/config_user.yaml](config/config_user.yaml) before launching.

- **Without EEG**, set `enabled: false` under `eeg`. Leave `audio.library` set to `ptb`. If needed, explicitly select `sounddevice` for a behavioral demonstration.
- **With EEG**, set `eeg.port` to the acquisition device. The supplied configuration enables EEG on `COM17` and requires PTB audio. If the connection fails, the operator can quit or explicitly continue without markers.
- **Language** defaults to English. Set `app.language` to `fa` for Persian instructions. Both languages use the same letter recordings.

```powershell
python main.py
```

Choose **Settings** to adjust the task, or **Run Test** to review the plan. Use a pseudonymous participant ID. Press Space to continue and Q to quit.

**The short defaults are for familiarization.** Each five-trial baseline contains one target. A single miss can leave that baseline without an RT estimate. The bimodal sequence can also leave a transition without target trials. Set the trial counts for your study before collection. Each mixed-task total must be divisible by three.

## Timing and scoring

The default sequence is a 250 ms fixation, a blank interval sampled in whole frames between 700 and 1,000 ms, then a 500 ms cognitive stimulus interval. Visual letters are followed by full-screen static. The requested 16 ms mask occupies one frame at 60 Hz or two at 120 Hz, about 16.7 ms in either case. Auditory masking is off.

The first Left or Right press after onset determines the score. A press before 100 ms is early. A later correction cannot replace it. In cognitive trials, the response window lasts until the next stimulus onset or the end of the final response window. A keypress during fixation may therefore belong to the preceding trial. [Motor trials](MOTOR_PROTOCOL.md) have a separate timeout and restart rule.

With response markers enabled, only a first arrow press inside the valid interval sends a marker. A wrong choice or false alarm still qualifies. Software timestamps describe scheduling and dispatch. Before collecting EEG, check physical alignment on the acquisition system using a photodiode, audio loopback and recorded markers.

## Read the results

The task writes trial CSVs and session settings to `data/raw`, event CSVs to `data/events` and session workbooks to `data/summary`. Keep the folders together so the analysis can match trials and events. CSVs are saved between stages. A forced shutdown can lose the current stage.

```powershell
python data/analysis_tool/analyze.py --all --no-open
```

Open the HTML report or Excel workbook under `data/analysis_tool/reports`. Start with **Data Quality**, then check the sample sizes behind each estimate. Results are separate for each participant and session.

For a **visual switch cost**, the analysis takes the median RT for visual targets following an auditory trial and subtracts the median for visual targets following a visual trial. For example, 410 ms minus 370 ms gives a 40 ms cost. Only eligible correct target responses contribute. The first trial of each segment has no preceding modality. If either estimate is missing, the cost is blank.

## Reproducibility

The [audio manifest](stimuli/audio_bank/manifest.json) records the source hashes and processing history of the [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) letter bank, generated with the `am_michael` voice. Each default stereo WAV contains 24,000 frames at 48 kHz. The shorter files use a 300 ms lookup key but contain about 235?250 ms of audio after trimming. Use `audio_file_duration_s` for the file length.

Archive the session JSON, raw and event files, software environment, hardware settings and Git revision with each study. Version 8 records `final_v8_first_response_eeg` as its protocol revision. The configuration token `final_v2` is shared across releases.

```powershell
python -m unittest discover -s tests
```

The tests cover seeded trial generation, simulated timing, response markers, scoring and exports. They cannot establish physical latency or the reliability of an individual participant's switch cost.

## Changes affecting comparisons

| Version | Change |
| --- | --- |
| 8.0.0 | Limited response markers to the first in-window arrow press and added PTB keyboard polling between flips. Earlier recordings can contain additional response markers. |
| 7.0.0 | Changed the requested visual mask from 10 to 16 ms and required PTB audio for EEG. Added audio and response timing diagnostics. |
| 6.0.0 | Replaced the centered mask with full-screen static and moved CSV writes between stages. |
| 5.2.0 | Added trial-to-event links and explicit RT eligibility in exports. |
| 5.1.1 | Reduced startup and recording overhead while preserving timing and scoring rules. |
| 5.1.0 | Preloaded visual stimuli and linked stimulus markers to software onsets. |
| 5.0.0 | Made the first arrow press decisive for accuracy and RT, including early and late responses. |

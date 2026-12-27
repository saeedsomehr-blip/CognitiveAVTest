# Simple reaction time blocks

[Back to CognitiveAVTest](README.md)

Each block uses one response throughout. Participants know which key to press before the stimulus arrives. The four blocks run in a fixed order.

| Order | Block | Letter | Key and finger |
| --- | --- | --- | --- |
| 1 | Visual target | B | Left Arrow, index |
| 2 | Visual non-target | Any letter except B | Right Arrow, middle |
| 3 | Auditory target | B | Left Arrow, index |
| 4 | Auditory non-target | Any letter except B | Right Arrow, middle |

B is the default target. Changing the target updates all four blocks.

## When a trial counts

Each block starts with five practice trials when practice is enabled. The main block stops at ten valid responses or fifteen completed attempts, whichever comes first. These limits and the two-second timeout are configurable under `final_protocol.motor`.

- A press during fixation or the blank interval restarts the pending motor trial after a warning. A restart does not consume an attempt.
- The first arrow press after onset determines the score. A valid observation requires the instructed key at or after the minimum RT and before timeout.
- A wrong first key displays a reminder. A later valid press of the instructed key can end the presentation, but the original error stands. Only the first in-window choice can generate a [response marker](EEG_TRIGGER_CODES.md).
- Visual letters remain visible until the instructed response or timeout. Audio plays once and stops if the trial ends during playback.

For example, pressing Right at 220 ms and Left at 390 ms in a visual target block ends the presentation after the correction. The recorded choice is Right, the score is incorrect, and neither RT enters the valid motor sample.

## Interpretation

Report the median eligible RT and the number of valid responses for each block. If the attempt cap is reached early, the stop reason is `insufficient_valid_trials`. Retain the achieved sample size when reporting this outcome.

Simple RT combines sensory processing, response preparation, movement and device latency. Separating premotor and motor components requires additional measurements, as illustrated by [Botwinick and Thompson (1966)](https://pubmed.ncbi.nlm.nih.gov/5902149/). Finger, key, stimulus category and block order also vary together here. A difference between the two fingers cannot be attributed to finger speed alone.

Ten valid responses is a practical default for a short session. [Eckner and colleagues](https://pmc.ncbi.nlm.nih.gov/articles/PMC4704438/) studied trial counts with a different response apparatus. Their reliability estimates do not establish precision for this keyboard task. Pilot the intended setup before interpreting small individual differences.

from __future__ import annotations

import math
import random


def response_timing(rt: float, minimum: float, deadline: float) -> str:
    """Shared bounds for first-press scoring and live EEG dispatch."""
    if rt < minimum:
        return "early"
    return "valid" if rt < deadline else "late"


def random_blank_frames(
    minimum_s: float, maximum_s: float, refresh_hz: float, rng: random.Random
) -> int:
    """Sample complete blank frames wholly inside the requested delay range."""
    if not all(math.isfinite(float(v)) for v in (minimum_s, maximum_s, refresh_hz)):
        raise ValueError("Blank timing must be finite.")
    if minimum_s < 0 or maximum_s < minimum_s or refresh_hz <= 0:
        raise ValueError("Invalid blank timing range or refresh rate.")
    low = max(1, math.ceil(minimum_s * refresh_hz - 1e-9))
    high = math.floor(maximum_s * refresh_hz + 1e-9)
    if low > high:
        raise ValueError(
            "Blank timing range contains no complete display-frame interval."
        )
    return rng.randint(low, high)


def mask_frame_count(duration_s: float, refresh_hz: float) -> int:
    """A disabled mask occupies no frames. A positive mask occupies at least one."""
    return stimulus_frame_count(duration_s, refresh_hz) if duration_s > 0 else 0


def stimulus_frame_count(duration_s: float, refresh_hz: float) -> int:
    """Quantize a positive final-protocol exposure to complete display frames."""
    if float(duration_s) <= 0 or float(refresh_hz) <= 0:
        raise ValueError("Stimulus duration and refresh rate must be positive.")
    return max(1, round(float(duration_s) * float(refresh_hz)))


def pre_onset_interval_ms(
    previous_onset_s: float | None,
    current_onset_s: float | None,
) -> float | None:
    """Measured onset-to-onset foreperiod for the current trial."""
    if previous_onset_s is None or current_onset_s is None:
        return None
    return round((float(current_onset_s) - float(previous_onset_s)) * 1000.0, 3)

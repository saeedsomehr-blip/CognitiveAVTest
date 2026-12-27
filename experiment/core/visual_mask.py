"""Seeded TV-static textures, generated before measured stimulus presentation."""

import numpy as np

VISUAL_MASK_KIND = "static_noise_fullscreen"


def static_noise_image(grid: int, contrast: float, seed: int) -> np.ndarray:
    """Return independent black/white noise pixels in PsychoPy's [-1, 1] range."""
    rng = np.random.default_rng(int(seed))
    bits = rng.integers(0, 2, size=(grid, grid))
    return np.where(bits, np.float32(contrast), np.float32(-contrast))

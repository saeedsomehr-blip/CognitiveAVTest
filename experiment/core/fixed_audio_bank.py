from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Mapping


class FixedAudioBank:
    """Read-only lookup for the prebuilt letter bank.

    There is deliberately no synthesis, resampling, compression, padding, or
    file creation in this class.  A missing key is a configuration/build error.
    """

    def __init__(self, cfg: Mapping):
        root = Path(cfg["paths"].get("fixed_audio_bank_dir", "stimuli/audio_bank"))
        self.root = root
        manifest_path = root / "manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(
                f"Fixed audio bank is missing: {manifest_path}. Restore the packaged audio bank."
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.sample_rate = int(manifest["sample_rate_hz"])
        self._index = {}
        for row in manifest["files"]:
            prefix = (row["letter"], int(row["samples"]))
            routed = row["routed"]
            ear = routed.rsplit("_", 1)[-1].removesuffix(".wav")
            self._index[(*prefix, ear)] = routed

    def _samples(self, duration_s: float) -> int:
        return int(round(float(duration_s) * self.sample_rate))

    def prepare_letter(
        self, *, letter: str, ear: str, duration_s: float,
        sample_rate: int | None = None,
    ) -> Path:
        letter = str(letter).strip().upper()
        if sample_rate is not None and int(sample_rate) != self.sample_rate:
            raise ValueError(f"Fixed audio bank requires {self.sample_rate} Hz")
        key = (letter, self._samples(duration_s), str(ear).lower())
        try:
            path = self.root / self._index[key]
        except KeyError as exc:
            raise KeyError(
                f"No prebuilt WAV for letter={letter}, ear={ear}, duration_s={duration_s:.9f}"
            ) from exc
        if not path.exists():
            raise FileNotFoundError(path)
        return path

    def prepare_auditory_mask(self, *, duration_s: float, sample_rate: int | None = None) -> Path:
        """Return the prebuilt post-audio cue, using the legacy mask filename."""
        if sample_rate is not None and int(sample_rate) != self.sample_rate:
            raise ValueError(f"Fixed audio bank requires {self.sample_rate} Hz")
        us = int(round(float(duration_s) * 1_000_000.0))
        path = self.root / "masks" / f"auditory_mask_{us:06d}us_both.wav"
        if not path.exists():
            raise FileNotFoundError(
                f"Auditory mask is missing: {path}. Supply the WAV or set the auditory mask duration to zero."
            )
        return path

    def source_active_duration_s(self, source_path: Path) -> float:
        with wave.open(str(source_path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate())

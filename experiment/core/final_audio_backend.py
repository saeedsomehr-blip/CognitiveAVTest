"""Choose and verify the audio backend for the final protocol at startup."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
from typing import Any


def _missing_sounddevice_reason() -> str:
    """Distinguish an absent plugin from one PsychoPy cannot discover."""
    try:
        distribution = metadata.distribution("psychopy-sounddevice")
    except metadata.PackageNotFoundError:
        return "psychopy-sounddevice is not installed in this PsychoPy environment"
    groups = sorted(
        {
            point.group
            for point in distribution.entry_points
            if "sounddevice" in point.name.lower()
            or "sounddevice" in point.value.lower()
        }
    )
    if "psychopy.sound" in groups and "psychopy.sound.backends" not in groups:
        return (
            f"psychopy-sounddevice {distribution.version} is installed, but its "
            "legacy 'psychopy.sound' entry point is not discovered by "
            "PsychoPy 2026's 'psychopy.sound.backends' registry"
        )
    return (
        f"psychopy-sounddevice {distribution.version} is installed but PsychoPy "
        f"does not register it as a sound backend (entry-point groups: {groups})"
    )


def _load_direct_sounddevice_class() -> type:
    """Load the plugin without relying on PsychoPy's backend registry."""
    from psychopy_sounddevice.backend_sounddevice import SoundDeviceSound

    return SoundDeviceSound


def _load_direct_ptb_class() -> type:
    from psychopy.sound.backend_ptb import SoundPTB

    return SoundPTB


def _probe_backend(
    sound_module: Any, path: Path, expected: str, sample_rate_hz: int
) -> None:
    probe = sound_module.Sound(
        value=str(path),
        stereo=True,
        hamming=False,
        preBuffer=-1,
        sampleRate=sample_rate_hz,
    )
    try:
        actual = f"{type(probe).__module__}.{type(probe).__name__}"
        if expected not in actual.lower():
            raise RuntimeError(f"PsychoPy created {actual!r} instead of {expected!r}")
    finally:
        stop = getattr(probe, "stop", None)
        if callable(stop):
            try:
                stop()
            except Exception:
                pass  # Cleanup must not hide the backend result.


def select_final_audio_backend(
    sound_module: Any,
    prefs: Any,
    *,
    probe_wav_path: str | Path,
    library: str,
    sample_rate_hz: int = 48_000,
) -> str:
    """Load only the selected backend. A WAV probe cannot validate physical latency."""
    if library not in {"ptb", "sounddevice"}:
        raise ValueError(f"Unknown audio library: {library}")
    path = Path(probe_wav_path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio probe is missing: {path}")
    original = sound_module.Sound
    prefs.hardware["audioLib"] = [library]
    try:
        sound_module.Sound = (_load_direct_ptb_class() if library == "ptb"
                              else _load_direct_sounddevice_class())
        _probe_backend(sound_module, path, library, sample_rate_hz)
    except Exception as exc:
        sound_module.Sound = original
        detail = _missing_sounddevice_reason() if library == "sounddevice" and isinstance(exc, ImportError) else ""
        raise RuntimeError(f"Cannot initialize {library} at {sample_rate_hz} Hz. "
                           f"No automatic fallback. {exc} {detail}") from exc
    sound_module.audioLib = library
    return library

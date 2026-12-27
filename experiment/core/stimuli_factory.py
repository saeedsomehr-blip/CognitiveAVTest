from __future__ import annotations

from dataclasses import dataclass

from psychopy import prefs, sound, visual

from .fixed_audio_bank import FixedAudioBank


@dataclass(frozen=True)
class VisualStimuli:
    letters: dict[str, visual.TextStim]
    fixation_stim: visual.TextStim


class StimuliFactory:
    """Prepare visual stimuli and fixed stereo audio before acquisition."""

    def __init__(self, win: visual.Window, cfg_raw: dict):
        self.win = win
        self.cfg = cfg_raw

        disp = cfg_raw.get("display", {})
        self.font = disp.get("font", "Arial")
        self.text_height = float(disp.get("text_height", 0.12))
        self.fixation_text = str(disp.get("fixation", "+"))
        self.fixation_height = float(disp.get("fixation_height", self.text_height))
        self.text_color = disp.get("text_color", "white")

        audio_cfg = cfg_raw.get("audio", {})
        # Use the backend selected by the startup WAV probe.
        selected_library = cfg_raw.get("_runtime_audio_backend") or getattr(sound, "audioLib", None)
        if not selected_library:
            selected_library = prefs.hardware.get("audioLib", [])
        if isinstance(selected_library, (list, tuple)):
            selected_library = selected_library[0] if selected_library else ""
        self._audio_library = str(selected_library).strip().lower()
        self._audio_volume = float(audio_cfg.get("volume", 1.0))
        self._audio_sample_rate = int(audio_cfg.get("sample_rate_hz", 48000))
        if self._audio_sample_rate <= 0:
            raise ValueError("audio.sample_rate_hz must be greater than zero")
        self._latency_class = self._resolve_latency_class(
            audio_cfg.get("latency_mode", "3")
        )
        self._audio_bank = FixedAudioBank(cfg_raw)


    def create_visual_stimuli(self) -> VisualStimuli:
        letters = {
            letter: visual.TextStim(
                win=self.win, text=letter, font=self.font, height=self.text_height,
                color=self.text_color, pos=(0.0, 0.0), autoLog=False,
            )
            for letter in dict.fromkeys(self.cfg["stimuli"]["letters"])
        }
        fixation_stim = visual.TextStim(
            win=self.win,
            text=self.fixation_text,
            font=self.font,
            height=self.fixation_height,
            color=self.text_color,
            pos=(0.0, 0.0),   # Center
            autoLog=False,
        )
        for stimulus in (*letters.values(), fixation_stim):
            stimulus.draw()
        self.win.clearBuffer()
        return VisualStimuli(letters=letters, fixation_stim=fixation_stim)

    def load_letter(self, letter: str, duration_s: float) -> tuple[sound.Sound, float]:
        """Resolve the WAV once and keep its actual duration with the loaded sound."""
        path = self._audio_bank.prepare_letter(
            letter=letter, ear="both", duration_s=duration_s, sample_rate=self._audio_sample_rate,
        )
        return self._load_prepared_sound(path, self._audio_volume), self._audio_bank.source_active_duration_s(path)

    def get_auditory_mask_sound(self, *, duration_s: float, volume: float) -> sound.Sound:
        path = self._audio_bank.prepare_auditory_mask(
            duration_s=duration_s, sample_rate=self._audio_sample_rate,
        )
        return self._load_prepared_sound(path, volume)

    def _load_prepared_sound(self, path, volume: float) -> sound.Sound:
        try:
            prepared = self._load_sound_file(str(path))
        except Exception as exc:
            raise RuntimeError(
                f"Cannot load {path.name} at {self._audio_sample_rate} Hz. "
                "Check the default audio output and restart PsychoPy."
            ) from exc
        prepared.setVolume(float(volume))
        return prepared

    def _load_sound_file(self, path: str) -> sound.Sound:
        kwargs = {"value": path, "stereo": True, "hamming": False, "preBuffer": -1, "autoLog": False}
        # Some PTB versions accept latency mode only through preferences.
        if self._audio_library == "ptb" and self._latency_class is not None:
            kwargs["latencyClass"] = self._latency_class
        try:
            return sound.Sound(**kwargs)
        except TypeError:
            if "latencyClass" not in kwargs:
                raise
            del kwargs["latencyClass"]
            return sound.Sound(**kwargs)

    @staticmethod
    def _resolve_latency_class(latency_mode) -> int | None:
        if latency_mode is None or str(latency_mode).strip() == "":
            return 3
        if isinstance(latency_mode, int):
            return max(0, min(4, int(latency_mode)))
        mode = str(latency_mode).strip().lower()
        if mode.isdigit():
            return max(0, min(4, int(mode)))
        mapping = {
            "low": 3,
            "balanced": 2,
            "medium": 2,
            "high": 1,
            "relaxed": 1,
            "aggressive": 4,
            "very_low": 4,
        }
        return mapping.get(mode, 3)

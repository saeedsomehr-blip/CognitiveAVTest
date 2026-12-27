from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TriggerRecord:
    code: int
    wall_s: float
    mono_s: float
    stimulus_onset_s: float | None = None
    sequence: int | None = None


class EEGTrigger:
    """Small serial trigger adapter synchronized by PsychoPy screen flips."""

    def __init__(self, cfg: dict[str, Any] | None = None):
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", False))
        self.fail_if_unavailable = bool(cfg.get("fail_if_unavailable", True))
        self.port_name = str(cfg.get("port", "COM17"))
        self.baudrate = int(cfg.get("baudrate", 9600))
        self.timeout_s = float(cfg.get("timeout_s", 0.1))
        self.write_timeout_s = float(cfg.get("write_timeout_s", 0.005))
        self.ser = None
        self._write_lock = threading.Lock()
        self._records: list[TriggerRecord] = []
        self.sent_count = 0
        self.failure_count = 0
        self.max_send_ms = 0.0
        self.last_error: str | None = None
        if not self.enabled:
            return
        try:
            import serial

            self.ser = serial.Serial(
                port=self.port_name,
                baudrate=self.baudrate,
                timeout=self.timeout_s,
                write_timeout=self.write_timeout_s,
            )
            print(f"EEG serial connection opened successfully: {self.port_name}")
        except Exception as exc:
            self.ser = None
            message = f"EEG connection failed on {self.port_name}: {exc}"
            if self.fail_if_unavailable:
                raise RuntimeError(message) from exc
            self.last_error = message
            print(f"WARN: {message}. Continuing without EEG triggers.")

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> "EEGTrigger":
        return cls(cfg.get("eeg", {}))

    @property
    def available(self) -> bool:
        return self.ser is not None and bool(getattr(self.ser, "is_open", False))

    def send(
        self, value: int, mono_s: float | None = None, *, record: bool = True,
        stimulus_onset_s: float | None = None,
    ) -> TriggerRecord | None:
        """Send one trigger byte followed by the zero reset byte."""
        with self._write_lock:
            return self._send_locked(value, mono_s, record, stimulus_onset_s)

    def _send_locked(self, value, mono_s, record, stimulus_onset_s):
        if not self.enabled or self.last_error is not None:
            return
        if not self.available:
            self.failure_count += 1
            self.last_error = f"EEG trigger {value} failed because {self.port_name} was closed."
            return
        value = int(value)
        if not 1 <= value <= 255:
            raise ValueError(f"EEG trigger code must be in 1..255, got {value}")
        send_started = time.monotonic()
        try:
            # One bounded write preserves the marker/reset byte order without
            # waiting for two serial flushes inside the screen-flip callback.
            written = self.ser.write(bytes([value, 0]))
            if written != 2:
                raise RuntimeError(f"only {written} of 2 trigger bytes were queued")
            self.sent_count += 1
            self.max_send_ms = max(
                self.max_send_ms, (time.monotonic() - send_started) * 1000.0,
            )
            sent = TriggerRecord(
                code=value,
                wall_s=time.time(),
                mono_s=time.monotonic() if mono_s is None else float(mono_s),
                stimulus_onset_s=stimulus_onset_s,
                sequence=self.sent_count,
            )
            if record:
                self._records.append(sent)
            return sent
        except Exception as exc:
            self.failure_count += 1
            # Keep the flip callback bounded; report and close outside it.
            self.last_error = f"EEG trigger {value} failed on {self.port_name}: {exc}"

    def drain_records(self) -> list[TriggerRecord]:
        records = list(self._records)
        self._records.clear()
        return records

    def close(self) -> None:
        if self.ser is not None:
            try:
                if self.ser.is_open:
                    self.ser.close()
                    print("EEG serial port closed.")
            except OSError as exc:
                if self.last_error is None:
                    self.last_error = f"EEG connection close failed on {self.port_name}: {exc}"
            finally:
                self.ser = None

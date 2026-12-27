"""Final-only display phases and continuous key collection.

Window, keyboard and clock are injected so the actual trial loop can be tested
without an installed PsychoPy or an audio/display device.
"""

from __future__ import annotations

import math
import random
import time
import threading
from typing import Callable

from .final_timing import mask_frame_count, random_blank_frames, response_timing, stimulus_frame_count
from .types import EventLog, KeyPress, Response, Trial


class FinalTrialRuntime:
    def __init__(
        self, *, win, kb, now: Callable[[], float], cfg: dict, warning_draw=None,
        eeg_trigger=None, motor_error_draw=None,
    ):
        self.win, self.kb, self.now, self.cfg = win, kb, now, cfg
        self.final = cfg["final_protocol"]
        self.hz = float(
            cfg.get("_final_refresh_hz") or cfg.get("display", {}).get("refresh_hz", 60)
        )
        self.frame_period = getattr(win, "monitorFramePeriod", None) or 1 / self.hz
        # Fixation and the common post-stimulus interval are constant for this stage.
        self.fixation_frames = stimulus_frame_count(float(self.final["fixation_duration_s"]), self.hz)
        self.post_frames = mask_frame_count(
            max(float(self.final["visual_mask_duration_s"]), float(self.final["auditory_mask_duration_s"])),
            self.hz,
        )
        self.scheduled_audio = cfg.get("_runtime_audio_backend") == "ptb"
        mode = str(cfg.get("audio", {}).get("latency_mode", "3")).strip().lower()
        lead_s = 0.35 if mode in {"0", "1", "relaxed", "high"} else 0.1
        self.audio_lead_frames = math.ceil(lead_s / self.frame_period)
        self.quit_key = str(cfg["keys"]["ui_quit"]).lower()
        self.warning_draw = warning_draw
        self.eeg_trigger = eeg_trigger
        self.motor_error_draw = motor_error_draw
        self._seen_down: dict[str, float] = {}
        self._foreperiod_identity = None
        self._foreperiod_rng = None
        self.current_response = None
        self._active_mask = None
        self._reader = None
        self._reading = threading.Lock()
        self._stop = threading.Event()
        self._window = None
        self._read_error = None
        self._pending = []
        # Keyboard RTs share this reset epoch; tDown may use another clock origin.
        clock_time = getattr(self.kb.clock, "getTime", None)
        self._keyboard_epoch_mono = (
            self.now() - float(clock_time()) if callable(clock_time) else None
        )

    def start_reader(self):
        """Supplement frame polls only on the asynchronous PTB keyboard backend."""
        if not (self.eeg_trigger and self.eeg_trigger.enabled
                and self.cfg.get("eeg", {}).get("response_triggers_enabled", True)):
            return
        if self.cfg.get("_runtime_response_reader") == "frame_fallback":
            return
        if getattr(self.kb, "getBackend", lambda: None)() != "ptb":
            print("WARN: PTB keyboard unavailable. Response dispatch uses frame polling.")
            self.cfg["_runtime_response_reader"] = "frame"
            return
        self._keyboard_epoch_mono = self.now() - float(self.kb.clock.getTime())
        self.cfg["_runtime_response_reader"] = "ptb_worker"
        reader = threading.Thread(target=self._read_between_frames, name="response-reader", daemon=True)
        reader.start()
        self._reader = reader

    def stop_reader(self):
        self._window = None
        if self._reader is not None:
            self._stop.set()
            self._reader.join()
            self._reader = None

    def _read_between_frames(self):
        # A fixed keyboard clock avoids resetting timestamps during a queue read.
        # Only the main thread draws, checks held keys and changes trial windows.
        while not self._stop.wait(.001):
            window = self._window
            if window is None or window[0].keys:
                continue
            with self._reading:
                if window is not self._window or window[0].keys:
                    continue
                try:
                    keys = self.kb.getKeys(waitRelease=False, clear=True)
                except Exception:
                    # Some device drivers permit reads only from the main thread.
                    # Keep foreground polling. Do not retry failed marker writes.
                    self.cfg["_runtime_response_reader"] = "frame_fallback"
                    return
                try:
                    if not keys:
                        continue
                    if window is not self._window:
                        # An onset crossed this read. Let the main poll assign ownership.
                        self._pending.extend(keys)
                        continue
                    resp, previous, motor = window
                    self._consume(keys, resp, previous, motor, False)
                except BaseException as exc:
                    self._read_error = exc
                    return

    def event(self, resp: Response, kind: str, *, mono=None, key=None, wall=None, sequence=None) -> EventLog:
        stamp = self.now() if mono is None else float(mono)
        event = EventLog(
            event_type=kind,
            wall_s=time.time() if wall is None else wall,
            mono_s=stamp,
            key=key,
            eeg_marker_sequence=sequence,
            rt_s=(
                stamp - resp.stim_onset_mono_s
                if resp.stim_onset_mono_s is not None
                else None
            ),
        )
        resp.events.append(event)
        return event

    def flip(self, resp: Response, draw=None, kind=None):
        if self._active_mask is not None and draw != self._active_mask[2]:
            trial, owner, _ = self._active_mask

            def end_mask():
                event = self.event(owner, "visual_mask_offset")
                trial.meta["visual_mask_offset_mono_s"] = event.mono_s
                trial.meta["actual_visual_mask_duration_ms"] = round(
                    (event.mono_s - trial.meta["visual_mask_onset_mono_s"]) * 1000, 3
                )

            self.win.callOnFlip(end_mask)
            self._active_mask = None
        if draw is not None:
            draw()
        if kind is not None:
            self.win.callOnFlip(self.event, resp, kind)
        return self.win.flip()

    def held(self) -> bool:
        # A backend without held-key state cannot safely run motor calibration.
        with self._reading:
            return any(self.kb.getState(["left", "right"]))

    def response_marker(self, resp: Response, name: str, down_s: float | None):
        """Send at detection time, while the ordinary key event retains key-down time."""
        eeg = self.cfg.get("eeg", {})
        if self.eeg_trigger is None or not eeg.get("response_triggers_enabled", True):
            return
        code = eeg.get("codes", {}).get(f"response_{name}", 60 if name == "left" else 61)
        sent = self.eeg_trigger.send(int(code), mono_s=self.now(), record=False)
        if sent is not None:
            # Keep the marker with the response owning this key (including carry-over).
            marker = self.event(resp, "eeg_response_trigger", mono=sent.mono_s, key=str(sent.code),
                                wall=sent.wall_s, sequence=sent.sequence)
            if down_s is not None:
                marker.response_dispatch_delay_ms = round((sent.mono_s - down_s) * 1000, 3)
        if self.eeg_trigger.last_error and self.eeg_trigger.fail_if_unavailable:
            raise RuntimeError(self.eeg_trigger.last_error)

    def poll(
        self,
        resp: Response,
        *,
        previous: Response | None = None,
        motor=False,
        pre=False,
    ) -> bool:
        """Log every key down; return whether a motor foreperiod was violated."""
        with self._reading:
            if self._read_error is not None:
                raise self._read_error
            keys = self.kb.getKeys(waitRelease=False, clear=True)
            if self._pending:
                keys = self._pending + list(keys)
                self._pending = []
            return self._consume(keys, resp, previous, motor, pre)

    def _consume(self, keys, resp, previous, motor, pre):
        premature = False
        if not keys:
            return False

        def key_time(key):
            rt = getattr(key, "rt", None)
            if rt is not None and self._keyboard_epoch_mono is not None:
                return self._keyboard_epoch_mono + float(rt)
            stamp = getattr(key, "tDown", None)
            return self.now() if stamp is None else float(stamp)

        if len(keys) > 1:
            keys.sort(key=key_time)
        for key in keys:
            name = str(key.name).lower()
            mono = key_time(key)
            if name == self.quit_key:
                self.event(resp, "keypress", mono=mono, key=name)
                raise KeyboardInterrupt
            owner = resp
            if previous is not None and (
                pre
                or (
                    resp.stim_onset_mono_s is not None and mono < resp.stim_onset_mono_s
                )
            ):
                owner = previous
            is_pre = owner.stim_onset_mono_s is None or mono < owner.stim_onset_mono_s
            duplicate = self._seen_down.get(name) == mono
            self._seen_down[name] = mono
            kind = "repeated_keypress" if duplicate else "keypress"
            if motor and (pre or is_pre) and name in {"left", "right"} and not duplicate:
                kind = "premature_keypress"
                premature = True
            elif is_pre and not duplicate:
                kind = "pre_stimulus_keypress"
            elif owner.keys and name in {"left", "right"} and not duplicate:
                kind = "extra_keypress"
            event = self.event(owner, kind, mono=mono, key=name)
            if name not in {"left", "right"} or duplicate or is_pre or (motor and pre):
                continue
            if motor and owner.keys:
                continue
            rt = mono - float(owner.stim_onset_mono_s)
            if motor and rt >= float(self.final["motor"]["response_timeout_s"]):
                event.event_type = "late_keypress"
            first = not owner.keys
            owner.keys.append(KeyPress(name, rt, event.wall_s, mono))
            minimum = owner.minimum_rt_s if owner.minimum_rt_s is not None else self.final["minimum_valid_rt_s"]
            deadline = (self.final["motor"]["response_timeout_s"] if motor
                        else owner.window_duration_s)
            # Errors of choice are responses. Early first presses still own scoring.
            if first and not premature and response_timing(rt, float(minimum), float(deadline)) == "valid":
                timed = getattr(key, "rt", None) is not None and self._keyboard_epoch_mono is not None
                self.response_marker(owner, name, mono if timed else None)
        return premature

    def warning(self, resp: Response):
        self.flip(resp, self.warning_draw, "premature_warning_onset")
        start = self.now()
        duration = float(self.final["motor"]["premature_warning_duration_s"])
        while self.now() - start < duration or self.held():
            self.poll(resp, motor=True, pre=True)
            self.flip(resp, self.warning_draw)
        self.poll(resp, motor=True, pre=True)
        self.flip(resp, kind="premature_warning_offset")

    def prepare(
        self,
        trial: Trial,
        resp: Response,
        fixation_draw,
        *,
        previous=None,
        motor=False,
        sound=None,
        auditory_mask=None,
    ):
        """Fixation, then random blank; motor mistakes restart this same trial."""
        identity = (trial.block.value, trial.trial_index)
        if identity != self._foreperiod_identity:
            self._foreperiod_identity = identity
            self._foreperiod_rng = random.Random(int(trial.meta["foreperiod_seed"]))
        rng = self._foreperiod_rng
        retries = int(trial.meta.get("premature_restart_count", 0))
        while True:
            audio_queued = False
            if motor:
                # The previous response may still be held. Wait for release
                # before starting a new fixation, while preserving all events.
                while self.held():
                    if self.poll(resp, motor=True, pre=True):
                        self.warning(resp)
                        retries += 1
                    self.flip(resp)
            frames = random_blank_frames(
                self.final["gap_min_s"], self.final["gap_max_s"], self.hz, rng
            )
            trial.meta.update(
                {
                    "blank_frames": frames,
                    "gap_s": frames / self.hz,
                    "isi_s": frames / self.hz,
                    "premature_restart_count": retries,
                }
            )
            self.flip(resp, fixation_draw, "fixation_onset")
            fixation_onset = self.now()
            violated = self.poll(resp, previous=previous, motor=motor, pre=True)
            for _ in range(self.fixation_frames - 1):
                if violated:
                    break
                self.flip(resp, fixation_draw)
                violated = self.poll(resp, previous=previous, motor=motor, pre=True)
            if not violated:
                self.flip(resp, kind="fixation_offset")
                blank_onset = self.now()
                violated = self.poll(resp, previous=previous, motor=motor, pre=True)
                next_core = self.win.getFutureFlipTime(clock=None)
                planned = next_core + (frames - 1) / self.hz
                trial.meta.update(
                    {
                        "fixation_onset_mono_s": fixation_onset,
                        "fixation_offset_mono_s": blank_onset,
                        "planned_stim_onset_mono_s": planned,
                        "actual_fixation_duration_ms": round(
                            (blank_onset - fixation_onset) * 1000, 3
                        ),
                        "audio_scheduled_ptb_s": "",
                        "audio_request_mono_s": "",
                        "audio_timing_mode": "none",
                    }
                )
                for remaining in range(frames, 0, -1):
                    if violated:
                        break
                    # Predict from a recent flip so earlier dropped frames do
                    # not shift the requested audio onset away from the display.
                    if (sound is not None and self.scheduled_audio
                            and remaining == min(frames, self.audio_lead_frames)):
                        when = (self.win.getFutureFlipTime(clock="ptb")
                                + (remaining - 1) * self.frame_period)
                        request_time = self.now()
                        sound.play(when=when)
                        audio_queued = True
                        self.event(resp, "audio_schedule_request", mono=request_time)
                        trial.meta.update(
                            audio_scheduled_ptb_s=when,
                            audio_request_mono_s=request_time,
                            audio_timing_mode="scheduled_ptb",
                        )
                        if auditory_mask is not None:
                            auditory_mask.play(
                                when=when + float(trial.meta["audio_file_duration_s"])
                            )
                            self.event(resp, "auditory_mask_schedule_request")
                    if remaining == 1:
                        break
                    self.flip(resp)
                    violated = self.poll(resp, previous=previous, motor=motor, pre=True)
                # Include keys received after the last blank-frame poll.
                violated = (
                    self.poll(resp, previous=previous, motor=motor, pre=True)
                    or violated
                )
            if not violated:
                return
            if audio_queued:
                sound.stop()
            self.event(resp, "motor_trial_restart")
            self.warning(resp)
            retries += 1

    def onset(self, trial: Trial, resp: Response, draw, *, callback=None, sound=None):
        resp.minimum_rt_s = float(trial.meta.get("minimum_valid_rt_s", self.final["minimum_valid_rt_s"]))

        def mark():
            self._window = None
            if self._reader is None:
                self.kb.clock.reset()
                self._keyboard_epoch_mono = self.now()
            event = self.event(resp, "stim_onset")
            event.rt_s = 0.0
            resp.stim_onset_mono_s = event.mono_s
            resp.stim_onset_wall_s = event.wall_s

        self.win.callOnFlip(mark)
        if callback is not None:
            self.win.callOnFlip(callback)
        if sound is not None and not self.scheduled_audio:

            def play():
                request_time = self.now()
                sound.play()
                self.event(resp, "audio_play_request", mono=request_time)
                trial.meta.update(
                    {
                        "audio_request_mono_s": request_time,
                        "audio_timing_mode": "flip_sounddevice",
                    }
                )

            self.win.callOnFlip(play)
        flip_time = self.flip(resp, draw)
        if sound is not None and self.scheduled_audio:
            trial.meta["_audio_flip_time"] = flip_time

    def offset(self, resp: Response, draw=None):
        def mark():
            event = self.event(resp, "stim_offset")
            resp.stim_offset_mono_s = event.mono_s

        self.win.callOnFlip(mark)
        self.flip(resp, draw)

    def cognitive(
        self,
        trial: Trial,
        fixation_draw,
        draw,
        mask_draw,
        *,
        previous=None,
        sound=None,
        auditory_mask=None,
        callback=None,
    ) -> Response:
        resp = Response()
        self.current_response = resp
        self.prepare(
            trial,
            resp,
            fixation_draw,
            previous=previous,
            sound=sound,
            auditory_mask=auditory_mask,
        )
        mask_played = False

        def poll():
            nonlocal mask_played
            self.poll(resp, previous=previous)
            if (
                auditory_mask is not None
                and not self.scheduled_audio
                and not mask_played
            ):
                if self.win.getFutureFlipTime(clock=None) - float(
                    resp.stim_onset_mono_s
                ) >= float(trial.meta["audio_file_duration_s"]):

                    def play_mask():
                        auditory_mask.play()
                        self.event(resp, "auditory_mask_play_request")

                    self.win.callOnFlip(play_mask)
                    mask_played = True

        self.onset(trial, resp, draw, sound=sound, callback=callback)
        poll()
        if self._reader is not None:
            self._window = (resp, previous, False)
        for _ in range(
            stimulus_frame_count(float(trial.meta["stim_duration_s"]), self.hz) - 1
        ):
            self.flip(resp, draw)
            poll()
        mask_frames = mask_frame_count(float(trial.meta["visual_mask_duration_s"]), self.hz) if mask_draw else 0
        trial.meta["visual_mask_frames"] = mask_frames
        self.offset(resp, mask_draw if mask_frames else None)
        if mask_frames:
            trial.meta["visual_mask_onset_mono_s"] = resp.stim_offset_mono_s
            self.event(resp, "visual_mask_onset", mono=resp.stim_offset_mono_s)
            self._active_mask = (trial, resp, mask_draw)
        poll()
        for index in range(1, self.post_frames):
            self.flip(resp, mask_draw if index < mask_frames else None)
            poll()
        return resp

    def motor(self, trial: Trial, fixation_draw, draw, *, callback=None, sound=None) -> Response:
        resp = Response()
        self.current_response = resp
        expected = set(trial.meta["expected_response_keys"])
        minimum_rt = float(trial.meta.get("minimum_valid_rt_s", self.final["minimum_valid_rt_s"]))
        timeout = float(self.final["motor"]["response_timeout_s"])

        def completed():
            # Only inspect events added since the last frame. A correction can
            # end presentation without changing the first press used for scoring.
            nonlocal checked
            while checked < len(resp.events):
                event = resp.events[checked]
                checked += 1
                if (event.event_type in {"keypress", "extra_keypress"}
                        and event.key in expected and event.rt_s is not None
                        and event.mono_s >= resp.stim_onset_mono_s
                        and minimum_rt <= event.rt_s < timeout):
                    return True
            return False

        def draw_motor():
            if draw is not None:
                draw()
            if resp.keys and resp.keys[0].key not in expected and self.motor_error_draw:
                self.motor_error_draw(next(iter(expected)))

        try:
            while True:
                self.prepare(trial, resp, fixation_draw, motor=True, sound=sound)
                checked = len(resp.events)
                self.onset(trial, resp, draw_motor, callback=callback, sound=sound)
                if self.poll(resp, motor=True):
                    # A hardware key down in the final poll-to-flip interval was
                    # premature even if it was delivered after this flip.
                    if sound is not None:
                        sound.stop()
                    self.event(resp, "motor_trial_restart")
                    self.warning(resp)
                    trial.meta["premature_restart_count"] += 1
                    resp.stim_onset_mono_s = None
                    resp.stim_onset_wall_s = None
                    resp.keys.clear()
                    continue
                if self._reader is not None:
                    self._window = (resp, None, True)
                while (
                    not completed() and self.now() - float(resp.stim_onset_mono_s) < timeout
                ):
                    self.flip(resp, draw_motor)
                    self.poll(resp, motor=True)
                self._window = None
                self.offset(resp)
                self.poll(resp, motor=True)
                return resp
        finally:
            if sound is not None:
                sound.stop()

    def finish(self, trial: Trial, resp: Response, fixation_draw):
        tail = Response()
        # The final response window has an ordinary post-stimulus waiting
        # sequence, without overwriting this trial's measured pre-onset fields.
        tail_trial = Trial(
            trial.trial_index, trial.block, trial.task_mode, meta=dict(trial.meta)
        )
        self.prepare(tail_trial, tail, fixation_draw, previous=resp)
        def close_window():
            self._window = None
            resp.window_duration_s = self.now() - float(resp.stim_onset_mono_s)

        self.win.callOnFlip(close_window)
        self.flip(tail, kind="response_window_end")
        self.poll(tail, previous=resp, pre=True)
        resp.events.extend(tail.events)
        trial.meta["response_deadline_s"] = resp.window_duration_s

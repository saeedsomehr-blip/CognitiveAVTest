from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List, Dict, Any


class Ear(str, Enum):
    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"


class TaskMode(str, Enum):
    SIMPLE = "simple"   # base blocks: target detection in one modality
    RULE = "rule"       # bi-modal/cross-modal target detection


class BlockId(str, Enum):
    MOTOR = "motor"
    MOTOR_NONTARGET = "motor_nontarget"
    MOTOR_AUDIO = "motor_audio"
    MOTOR_AUDIO_NONTARGET = "motor_audio_nontarget"
    BASE_VISUAL = "base_visual"
    BASE_AUDIO = "base_audio"
    BI_MODAL = "bi_modal"
    CROSS_MODAL = "cross_modal"


MOTOR_BLOCKS = (BlockId.MOTOR.value, BlockId.MOTOR_NONTARGET.value,
                BlockId.MOTOR_AUDIO.value, BlockId.MOTOR_AUDIO_NONTARGET.value)
FINAL_BLOCKS = (*MOTOR_BLOCKS, BlockId.BASE_VISUAL.value, BlockId.BASE_AUDIO.value,
                BlockId.BI_MODAL.value, BlockId.CROSS_MODAL.value)
TASK_VERSION = "8.0.0"
FINAL_PROTOCOL_REVISION = "final_v8_first_response_eeg"
RESPONSE_FINGERS = {"left": "index", "right": "middle"}


@dataclass
class Trial:
    trial_index: int
    block: BlockId
    task_mode: TaskMode

    # Visual channel
    visual_present: bool = False
    visual_value: Optional[str] = None     # target/non-target letter

    # Audio channel
    audio_present: bool = False
    audio_value: Optional[str] = None      # target/non-target letter
    audio_ear: Optional[Ear] = None        # playback channel

    # Whether any target response is expected. The legacy field name is retained
    # for data/API compatibility; response-key identity is stored in meta.
    expect_enter: bool = False

    # For reproducibility/debugging
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class KeyPress:
    key: str
    rt_s: float   # reaction time in seconds relative to stimulus onset
    t_wall_s: Optional[float] = None   # absolute wall-clock time (epoch seconds)
    t_mono_s: Optional[float] = None   # monotonic time (PsychoPy core.getTime)


@dataclass
class EventLog:
    event_type: str
    datetime_iso: Optional[str] = None
    wall_s: Optional[float] = None
    mono_s: Optional[float] = None
    rt_s: Optional[float] = None
    key: Optional[str] = None
    eeg_marker_sequence: Optional[int] = None
    response_dispatch_delay_ms: Optional[float] = None


@dataclass
class Response:
    keys: List[KeyPress] = field(default_factory=list)
    events: List[EventLog] = field(default_factory=list)
    stim_onset_wall_s: Optional[float] = None
    stim_onset_mono_s: Optional[float] = None
    stim_offset_mono_s: Optional[float] = None
    minimum_rt_s: Optional[float] = None
    window_duration_s: float = float("inf")

from __future__ import annotations

from typing import Any, Dict, Optional

from psychopy import gui


def show_participant_dialog(cfg: Dict[str, Any]) -> Optional[str]:
    """
    Prompt for participant ID before starting the test.
    Returns None if user cancels.
    """
    lang = str(cfg.get("app", {}).get("language", "en")).strip().lower()
    is_fa = lang == "fa"

    title = "شناسه آزمودنی" if is_fa else "Participant ID"
    label = "شناسه آزمودنی را وارد کنید:" if is_fa else "Enter participant ID:"
    error_title = "خطا" if is_fa else "Error"
    error_text = "شناسه آزمودنی نباید خالی باشد." if is_fa else "Participant ID cannot be empty."

    while True:
        dlg = gui.Dlg(title=title)
        dlg.addField(label, initial="")
        values = dlg.show()
        if not dlg.OK:
            return None

        data_from_dlg = getattr(dlg, "data", None)
        raw_values = values if isinstance(values, (list, tuple, dict)) else data_from_dlg
        if isinstance(raw_values, dict):
            participant_id = str(raw_values.get(label, "")).strip()
        elif isinstance(raw_values, (list, tuple)) and raw_values:
            participant_id = str(raw_values[0]).strip()
        else:
            participant_id = ""
        if participant_id:
            return participant_id

        err = gui.Dlg(title=error_title)
        err.addText(error_text)
        err.show()

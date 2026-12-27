from __future__ import annotations

import statistics
from typing import Any

from experiment.core.trial_phase import is_warmup_row


def motor_stop_factory(cfg: dict[str, Any]):
    """Collect the requested valid responses within the main-attempt limit."""
    motor_cfg = cfg["final_protocol"]["motor"]
    target = int(motor_cfg.get("valid_responses", 10))
    maximum = int(motor_cfg.get("max_attempts", 15))
    state = {"reason": "maximum_attempts", "target_valid_trials": target, "valid_trials": 0}

    def fixed_predicate(row, rows):
        del row
        main = [item for item in rows if not is_warmup_row(item)]
        rts = [float(item["rt_ms"]) for item in main
               if str(item.get("correct")) == "1"
               and item.get("expected_response") in {"left", "right"}
               and item.get("rt_ms") not in (None, "")]
        state["valid_trials"] = len(rts)
        if len(rts) >= target:
            state.update(reason="sample_complete", median_rt_ms=round(statistics.median(rts), 3),
                         mean_rt_ms=round(statistics.mean(rts), 3))
            return True
        if len(main) >= maximum:
            state["reason"] = "insufficient_valid_trials"
            return True
        return False

    return fixed_predicate, state

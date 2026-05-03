"""Token usage and cost tracker for baseline vs dual-model comparison."""

import os
from dataclasses import dataclass, field


@dataclass
class TaskMetrics:
    task_name: str
    mode: str               # "baseline" or "dual"
    lm_input_tokens: int = 0
    lm_output_tokens: int = 0
    sm_input_tokens: int = 0
    sm_output_tokens: int = 0
    task_success: bool = False
    iteration_count: int = 0
    wall_time_seconds: float = 0.0

    def total_cost_usd(self) -> float:
        lm_in_price = float(os.environ.get("LM_INPUT_PRICE_PER_M", "3.00"))
        lm_out_price = float(os.environ.get("LM_OUTPUT_PRICE_PER_M", "15.00"))
        sm_in_price = float(os.environ.get("SM_INPUT_PRICE_PER_M", "0.14"))
        sm_out_price = float(os.environ.get("SM_OUTPUT_PRICE_PER_M", "0.28"))
        return (
            self.lm_input_tokens * lm_in_price / 1_000_000
            + self.lm_output_tokens * lm_out_price / 1_000_000
            + self.sm_input_tokens * sm_in_price / 1_000_000
            + self.sm_output_tokens * sm_out_price / 1_000_000
        )

    def total_lm_tokens(self) -> int:
        return self.lm_input_tokens + self.lm_output_tokens

    def total_sm_tokens(self) -> int:
        return self.sm_input_tokens + self.sm_output_tokens


class Tracker:
    """Accumulates metrics across multiple task runs."""

    def __init__(self):
        self.records: list[TaskMetrics] = []

    def record(self, metrics: TaskMetrics):
        self.records.append(metrics)

    def from_state(
        self,
        task_name: str,
        mode: str,
        final_state: dict,
        wall_time: float,
    ) -> TaskMetrics:
        lm = final_state.get("lm_token_usage", {})
        sm = final_state.get("sm_token_usage", {})
        test_results = final_state.get("test_results", [])
        last_test = test_results[-1] if test_results else {}
        success = (
            last_test.get("status") == "pass"
            or final_state.get("status") == "success"
        )
        metrics = TaskMetrics(
            task_name=task_name,
            mode=mode,
            lm_input_tokens=lm.get("input", 0),
            lm_output_tokens=lm.get("output", 0),
            sm_input_tokens=sm.get("input", 0),
            sm_output_tokens=sm.get("output", 0),
            task_success=success,
            iteration_count=final_state.get("iteration_count", 0),
            wall_time_seconds=wall_time,
        )
        self.record(metrics)
        return metrics

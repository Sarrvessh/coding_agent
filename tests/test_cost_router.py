"""Tests for cost-aware SM-first routing."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent.cost_router import should_try_sm_first, sm_patch_attempt


SIMPLE_INDEX = {
    "symbol_index": {
        "calculate_total": {
            "type": "function",
            "file": "src/payment.py",
            "summary": "Calculate total with discount and tax.",
            "parameters": "(items, discount)",
        }
    },
    "file_symbols": {"src/payment.py": ["calculate_total"]},
    "file_summary": {"src/payment.py": "Payment total calculation logic."},
}


def test_routes_simple_localized_fix_to_sm():
    route, reason = should_try_sm_first("Fix the discount bug in calculate_total", SIMPLE_INDEX)
    assert route == "sm_first"
    assert reason


def test_routes_complex_feature_to_lm():
    route, reason = should_try_sm_first("Add rate limiting middleware and tests", SIMPLE_INDEX)
    assert route == "lm"
    assert reason


def test_sm_patch_attempt_returns_message_and_usage(tmp_path, mocker):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "payment.py").write_text("def calculate_total():\n    return 1\n", encoding="utf-8")
    (tmp_path / ".agent_index.json").write_text(json.dumps(SIMPLE_INDEX), encoding="utf-8")

    sm_response = """<patch>
--- a/src/payment.py
+++ b/src/payment.py
@@ -1,2 +1,2 @@
 def calculate_total():
-    return 1
+    return 2
</patch>"""
    mocker.patch("agent.cost_router.call_sm", return_value=(sm_response, {"input_tokens": 25, "output_tokens": 15}))

    message, usage = sm_patch_attempt(
        "Fix calculate_total",
        str(tmp_path),
        "src/payment.py: calculate_total",
    )

    assert "<patch>" in message.content
    assert usage == {"input": 25, "output": 15}


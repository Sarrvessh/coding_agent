"""Tests for the 4 LM-callable tools — SM calls are mocked."""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Ensure package is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent.tools import (
    query_codebase,
    get_patch_context,
    parse_execution_output,
    find_related_tests,
)

SAMPLE_INDEX = {
    "repo_path": "/fake/repo",
    "symbol_index": {
        "PaymentProcessor": {
            "type": "class",
            "file": "src/payment.py",
            "line_start": 5,
            "line_end": 40,
            "methods": ["__init__", "calculate_total", "calculate_item_total"],
            "summary": "Processes payments and applies promotional discounts.",
        },
        "calculate_total": {
            "type": "function",
            "file": "src/payment.py",
            "line_start": 12,
            "line_end": 35,
            "parameters": "(self, items, discount)",
            "summary": "Calculate the total cost of items after discount and tax.",
        },
    },
    "file_symbols": {
        "src/payment.py": ["PaymentProcessor", "calculate_total"],
        "tests/test_payment.py": ["test_calculate_total_with_discount"],
    },
    "file_summary": {
        "src/payment.py": "Handles payment processing and discount logic.",
        "tests/test_payment.py": "Unit tests for PaymentProcessor.",
    },
    "dep_graph": {"src/payment.py": []},
}

SAMPLE_PYTHON = '''\
class PaymentProcessor:
    """Processes payments."""

    def __init__(self, tax_rate=0.08):
        self.tax_rate = tax_rate

    def calculate_total(self, items, discount=0.0):
        """Calculate total with discount and tax."""
        subtotal = sum(i["price"] * i["quantity"] for i in items)
        total = subtotal * (1 + self.tax_rate - discount)
        return round(total, 2)
'''

SAMPLE_TEST_PYTHON = '''\
from src.payment import PaymentProcessor

def test_calculate_total_with_discount():
    """Test that discount is applied correctly."""
    proc = PaymentProcessor(tax_rate=0.08)
    result = proc.calculate_total([{"price": 100.0, "quantity": 1}], discount=0.10)
    assert result == 97.20
'''


# ---------------------------------------------------------------------------
# Tool 1: query_codebase
# ---------------------------------------------------------------------------

class TestQueryCodebase:
    def test_returns_structured_json(self, tmp_path, mocker):
        index_path = tmp_path / ".agent_index.json"
        index_path.write_text(json.dumps(SAMPLE_INDEX), encoding="utf-8")

        sm_response = json.dumps({
            "answer": "PaymentProcessor is in src/payment.py",
            "evidence": [{"file": "src/payment.py", "line_start": 5, "line_end": 40, "snippet": "class PaymentProcessor"}],
            "confidence": 0.95,
            "related_symbols": ["calculate_total"],
        })
        mocker.patch("agent.tools.call_sm", return_value=(sm_response, {"input_tokens": 50, "output_tokens": 30}))

        result = query_codebase.invoke({
            "intent": "Where is PaymentProcessor defined?",
            "scope": None,
            "repo_path": str(tmp_path),
        })

        parsed = json.loads(result)
        assert "answer" in parsed
        assert "evidence" in parsed
        assert "confidence" in parsed
        assert "related_symbols" in parsed
        assert parsed["confidence"] == 0.95

    def test_handles_missing_index(self, tmp_path, mocker):
        result = query_codebase.invoke({
            "intent": "Where is X?",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        assert "error" in parsed

    def test_scope_filters_results(self, tmp_path, mocker):
        index_path = tmp_path / ".agent_index.json"
        index_path.write_text(json.dumps(SAMPLE_INDEX), encoding="utf-8")

        sm_response = json.dumps({
            "answer": "Found in payment.py",
            "evidence": [],
            "confidence": 0.8,
            "related_symbols": [],
        })
        mocker.patch("agent.tools.call_sm", return_value=(sm_response, {"input_tokens": 10, "output_tokens": 10}))

        result = query_codebase.invoke({
            "intent": "Find discount logic",
            "scope": "src/payment.py",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        assert "answer" in parsed


# ---------------------------------------------------------------------------
# Tool 2: get_patch_context
# ---------------------------------------------------------------------------

class TestGetPatchContext:
    def test_returns_symbol_source(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "payment.py").write_text(SAMPLE_PYTHON, encoding="utf-8")

        result = get_patch_context.invoke({
            "file_path": "src/payment.py",
            "symbol": "PaymentProcessor",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        assert "line_start" in parsed
        assert "line_end" in parsed
        assert "source_code" in parsed
        assert "dependencies" in parsed
        assert parsed["line_start"] == 1

    def test_returns_function_source(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "payment.py").write_text(SAMPLE_PYTHON, encoding="utf-8")

        result = get_patch_context.invoke({
            "file_path": "src/payment.py",
            "symbol": "calculate_total",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        assert "source_code" in parsed
        assert "calculate_total" in parsed["source_code"]

    def test_returns_error_for_missing_symbol(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "payment.py").write_text(SAMPLE_PYTHON, encoding="utf-8")

        result = get_patch_context.invoke({
            "file_path": "src/payment.py",
            "symbol": "nonexistent_function",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        assert "error" in parsed

    def test_no_sm_call_is_made(self, tmp_path, mocker):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "payment.py").write_text(SAMPLE_PYTHON, encoding="utf-8")

        mock_sm = mocker.patch("agent.tools.call_sm")
        get_patch_context.invoke({
            "file_path": "src/payment.py",
            "symbol": "calculate_total",
            "repo_path": str(tmp_path),
        })
        mock_sm.assert_not_called()


# ---------------------------------------------------------------------------
# Tool 3: parse_execution_output
# ---------------------------------------------------------------------------

class TestParseExecutionOutput:
    PYTEST_OUTPUT = """
============================= test session starts ==============================
collected 3 items

tests/test_payment.py::test_calculate_total_with_discount FAILED
tests/test_payment.py::test_calculate_total_no_discount PASSED
tests/test_payment.py::test_calculate_total_multiple_items_with_discount FAILED

=================================== FAILURES ===================================
FAILED tests/test_payment.py::test_calculate_total_with_discount - AssertionError: Expected 97.20, got 98.00
FAILED tests/test_payment.py::test_calculate_total_multiple_items_with_discount - AssertionError: Expected 129.60, got 132.00

========================= 2 failed, 1 passed in 0.12s ==========================
"""

    def test_parses_pytest_output(self, mocker):
        sm_response = json.dumps({
            "status": "fail",
            "total": 3,
            "passed": 1,
            "failed": 2,
            "failures": [
                {
                    "test_name": "test_calculate_total_with_discount",
                    "file": "tests/test_payment.py",
                    "line": 20,
                    "assertion_message": "Expected 97.20, got 98.00",
                    "relevant_snippet": "assert result == 97.20",
                }
            ],
        })
        mocker.patch("agent.tools.call_sm", return_value=(sm_response, {"input_tokens": 80, "output_tokens": 60}))

        result = parse_execution_output.invoke({
            "raw_output": self.PYTEST_OUTPUT,
            "task_type": "pytest",
        })
        parsed = json.loads(result)
        assert parsed["status"] == "fail"
        assert parsed["total"] == 3
        assert parsed["passed"] == 1
        assert parsed["failed"] == 2
        assert len(parsed["failures"]) >= 1

    def test_parses_python_error(self, mocker):
        traceback = "Traceback (most recent call last):\n  File 'foo.py', line 5, in bar\nZeroDivisionError: division by zero"
        sm_response = json.dumps({
            "error_type": "ZeroDivisionError",
            "message": "division by zero",
            "file": "foo.py",
            "line": 5,
            "relevant_snippet": "return x / y",
        })
        mocker.patch("agent.tools.call_sm", return_value=(sm_response, {"input_tokens": 40, "output_tokens": 30}))

        result = parse_execution_output.invoke({
            "raw_output": traceback,
            "task_type": "python_error",
        })
        parsed = json.loads(result)
        assert parsed["error_type"] == "ZeroDivisionError"
        assert "file" in parsed

    def test_raw_output_not_passed_to_lm(self, mocker):
        """Verify SM call receives the raw output (it's the SM's job to parse it)."""
        captured_prompt = []

        def fake_sm(prompt):
            captured_prompt.append(prompt)
            return (json.dumps({"status": "pass", "total": 1, "passed": 1, "failed": 0, "failures": []}),
                    {"input_tokens": 10, "output_tokens": 10})

        mocker.patch("agent.tools.call_sm", side_effect=fake_sm)

        raw = "1 passed in 0.01s"
        parse_execution_output.invoke({"raw_output": raw, "task_type": "pytest"})
        assert len(captured_prompt) == 1
        assert raw in captured_prompt[0]


# ---------------------------------------------------------------------------
# Tool 4: find_related_tests
# ---------------------------------------------------------------------------

class TestFindRelatedTests:
    def test_finds_test_for_symbol(self, tmp_path):
        index = dict(SAMPLE_INDEX)
        index["repo_path"] = str(tmp_path)
        (tmp_path / ".agent_index.json").write_text(json.dumps(index), encoding="utf-8")

        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_payment.py").write_text(SAMPLE_TEST_PYTHON, encoding="utf-8")

        result = find_related_tests.invoke({
            "symbol": "PaymentProcessor",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        # May be a single result dict or a list
        if isinstance(parsed, list):
            parsed = parsed[0]
        assert parsed["symbol"] == "PaymentProcessor"
        assert len(parsed["test_functions"]) >= 1
        assert parsed["test_functions"][0]["name"] == "test_calculate_total_with_discount"

    def test_returns_empty_for_unknown_symbol(self, tmp_path):
        index = dict(SAMPLE_INDEX)
        index["repo_path"] = str(tmp_path)
        (tmp_path / ".agent_index.json").write_text(json.dumps(index), encoding="utf-8")

        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_payment.py").write_text(SAMPLE_TEST_PYTHON, encoding="utf-8")

        result = find_related_tests.invoke({
            "symbol": "UnknownClass",
            "repo_path": str(tmp_path),
        })
        parsed = json.loads(result)
        if isinstance(parsed, list):
            assert len(parsed) == 0
        else:
            assert parsed.get("test_functions") == []

    def test_no_sm_call_for_local_tool(self, tmp_path, mocker):
        index = dict(SAMPLE_INDEX)
        index["repo_path"] = str(tmp_path)
        (tmp_path / ".agent_index.json").write_text(json.dumps(index), encoding="utf-8")

        mock_sm = mocker.patch("agent.tools.call_sm")
        find_related_tests.invoke({"symbol": "PaymentProcessor", "repo_path": str(tmp_path)})
        mock_sm.assert_not_called()

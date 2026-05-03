"""Tests for the codebase indexer."""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent.codebase_index import build_index, generate_thumbnail, load_index, _extract_symbols_ts


TASK1_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tasks", "task1_bug_fix")


class TestSymbolExtraction:
    PAYMENT_SOURCE = '''\
class PaymentProcessor:
    """Processes payments."""

    def __init__(self, tax_rate=0.08):
        self.tax_rate = tax_rate

    def calculate_total(self, items, discount=0.0):
        """Calculate total with discount and tax."""
        subtotal = sum(i["price"] * i["quantity"] for i in items)
        return subtotal
'''

    def test_extracts_class(self):
        result = _extract_symbols_ts(self.PAYMENT_SOURCE, "payment.py")
        assert "PaymentProcessor" in result["symbols"]
        sym = result["symbols"]["PaymentProcessor"]
        assert sym["type"] == "class"
        assert "calculate_total" in sym.get("methods", []) or "calculate_total" in result["symbols"]

    def test_extracts_function(self):
        result = _extract_symbols_ts(self.PAYMENT_SOURCE, "payment.py")
        assert "calculate_total" in result["symbols"] or any(
            "calculate_total" in v.get("methods", []) for v in result["symbols"].values()
        )

    def test_extracts_imports(self):
        source = "import os\nfrom pathlib import Path\n"
        result = _extract_symbols_ts(source, "test.py")
        assert len(result["imports"]) == 2


class TestBuildIndex:
    def test_index_contains_payment_processor(self, mocker):
        mocker.patch(
            "agent.codebase_index.call_sm",
            return_value=("Payment module for processing transactions.", {"input_tokens": 20, "output_tokens": 10}),
        )
        if not os.path.isdir(TASK1_PATH):
            pytest.skip(f"Task 1 repo not found at {TASK1_PATH}")

        index = build_index(TASK1_PATH)

        assert "PaymentProcessor" in index["symbol_index"], (
            f"PaymentProcessor not found. Found: {list(index['symbol_index'].keys())}"
        )

    def test_index_contains_calculate_total(self, mocker):
        mocker.patch(
            "agent.codebase_index.call_sm",
            return_value=("Payment module.", {"input_tokens": 20, "output_tokens": 10}),
        )
        if not os.path.isdir(TASK1_PATH):
            pytest.skip(f"Task 1 repo not found at {TASK1_PATH}")

        index = build_index(TASK1_PATH)

        # calculate_total may be a standalone symbol or a method of PaymentProcessor
        has_calc = (
            "calculate_total" in index["symbol_index"]
            or any(
                "calculate_total" in v.get("methods", [])
                for v in index["symbol_index"].values()
            )
        )
        assert has_calc, f"calculate_total not found. Symbols: {list(index['symbol_index'].keys())}"

    def test_index_written_to_disk(self, mocker, tmp_path):
        mocker.patch(
            "agent.codebase_index.call_sm",
            return_value=("Some summary.", {"input_tokens": 10, "output_tokens": 5}),
        )
        # Create a minimal Python file in tmp_path
        (tmp_path / "foo.py").write_text("def bar(): pass\n", encoding="utf-8")
        build_index(str(tmp_path))
        assert (tmp_path / ".agent_index.json").exists()

    def test_load_index(self, mocker, tmp_path):
        mocker.patch(
            "agent.codebase_index.call_sm",
            return_value=("Summary.", {"input_tokens": 10, "output_tokens": 5}),
        )
        (tmp_path / "foo.py").write_text("class Foo:\n    def bar(self): pass\n", encoding="utf-8")
        build_index(str(tmp_path))
        loaded = load_index(str(tmp_path))
        assert "symbol_index" in loaded
        assert "file_summary" in loaded

    def test_thumbnail_under_token_limit(self, mocker, tmp_path):
        mocker.patch(
            "agent.codebase_index.call_sm",
            return_value=("Summary.", {"input_tokens": 10, "output_tokens": 5}),
        )
        (tmp_path / "foo.py").write_text("def hello(): pass\n", encoding="utf-8")
        index = build_index(str(tmp_path))
        thumbnail = generate_thumbnail(index, max_tokens=500)
        # 1 token ≈ 4 chars; 500 tokens ≈ 2000 chars + some slack
        assert len(thumbnail) <= 2500

    def test_file_summaries_generated(self, mocker, tmp_path):
        call_count = {"n": 0}

        def fake_sm(prompt):
            call_count["n"] += 1
            return ("A Python file.", {"input_tokens": 10, "output_tokens": 5})

        mocker.patch("agent.codebase_index.call_sm", side_effect=fake_sm)
        (tmp_path / "a.py").write_text("def a(): pass\n", encoding="utf-8")
        (tmp_path / "b.py").write_text("def b(): pass\n", encoding="utf-8")
        index = build_index(str(tmp_path))
        assert call_count["n"] >= 2
        assert len(index["file_summary"]) == 2

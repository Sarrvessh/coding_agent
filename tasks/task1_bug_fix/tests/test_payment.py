"""Tests for PaymentProcessor — currently FAIL due to the discount bug."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.payment import PaymentProcessor


def test_calculate_total_with_discount():
    """
    10% discount on $100 subtotal with 8% tax.
    Correct: 100 * (1 - 0.10) * (1 + 0.08) = 100 * 0.90 * 1.08 = 97.20
    Buggy:   100 * (1 + 0.08 - 0.10) = 100 * 0.98 = 98.00
    """
    processor = PaymentProcessor(tax_rate=0.08)
    items = [{"price": 100.0, "quantity": 1}]
    result = processor.calculate_total(items, discount=0.10)
    assert result == 97.20, f"Expected 97.20, got {result}"


def test_calculate_total_no_discount():
    """No discount: total = subtotal * (1 + tax_rate). Should work with both formulas."""
    processor = PaymentProcessor(tax_rate=0.10)
    items = [{"price": 50.0, "quantity": 2}]
    # subtotal = 100, total = 100 * 1.10 = 110.00 (no discount, both formulas agree)
    result = processor.calculate_total(items, discount=0.0)
    assert result == 110.00, f"Expected 110.00, got {result}"


def test_calculate_total_multiple_items_with_discount():
    """
    Multiple items with 20% discount and 8% tax.
    subtotal = 25*4 + 10*5 = 100 + 50 = 150
    Correct: 150 * (1 - 0.20) * (1 + 0.08) = 150 * 0.80 * 1.08 = 129.60
    Buggy:   150 * (1 + 0.08 - 0.20) = 150 * 0.88 = 132.00
    """
    processor = PaymentProcessor(tax_rate=0.08)
    items = [
        {"price": 25.0, "quantity": 4},
        {"price": 10.0, "quantity": 5},
    ]
    result = processor.calculate_total(items, discount=0.20)
    assert result == 129.60, f"Expected 129.60, got {result}"

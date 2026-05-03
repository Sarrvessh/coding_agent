# Task: Fix the Discount Bug in PaymentProcessor

The `calculate_total` method in `PaymentProcessor` (src/payment.py) applies the
discount incorrectly. Instead of applying the discount multiplicatively before tax,
it combines the discount and tax rate additively in a single expression.

**Buggy formula:**
```
total = subtotal * (1 + tax_rate - discount)
```

**Correct formula:**
```
total = subtotal * (1 - discount) * (1 + tax_rate)
```

The difference becomes significant when both discount and tax are non-zero.
For example, with a 10% discount on a $100 subtotal at 8% tax:
- Buggy:   $100 * (1 + 0.08 - 0.10) = $98.00
- Correct: $100 * (1 - 0.10) * (1 + 0.08) = $97.20

## Goal

Fix the bug so all 3 tests in `tests/test_payment.py` pass.
The test for no-discount already passes; the two tests with discounts currently fail.

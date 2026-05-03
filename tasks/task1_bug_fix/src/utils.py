"""Currency rounding and validation utilities."""

from decimal import Decimal, ROUND_HALF_UP


def round_currency(amount: float) -> float:
    """Round a monetary amount to 2 decimal places using banker's rounding."""
    return float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def validate_amount(amount: float) -> bool:
    """Return True if amount is a non-negative finite number."""
    try:
        return isinstance(amount, (int, float)) and amount >= 0 and not (amount != amount)
    except Exception:
        return False


def validate_discount(discount: float) -> bool:
    """Return True if discount is in the range [0.0, 1.0]."""
    return isinstance(discount, (int, float)) and 0.0 <= discount <= 1.0


def format_currency(amount: float, symbol: str = "$") -> str:
    """Format a monetary amount as a currency string."""
    return f"{symbol}{round_currency(amount):.2f}"

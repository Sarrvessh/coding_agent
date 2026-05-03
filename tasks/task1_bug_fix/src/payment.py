"""Payment processing module with discount calculation logic."""

from .utils import round_currency, validate_amount, validate_discount


class PaymentProcessor:
    """Processes payments and applies promotional discounts."""

    def __init__(self, tax_rate: float = 0.08):
        self.tax_rate = tax_rate

    def calculate_total(self, items: list[dict], discount: float = 0.0) -> float:
        """
        Calculate the total cost of items after discount and tax.

        Args:
            items: list of {"price": float, "quantity": int} dicts
            discount: fractional discount in [0, 1], e.g. 0.10 = 10% off

        Returns:
            Final total as a float rounded to 2 decimal places.

        Correct formula: total = subtotal * (1 - discount) * (1 + tax_rate)
        """
        if not validate_discount(discount):
            raise ValueError(f"Discount must be between 0 and 1, got {discount}")

        subtotal = 0.0
        for item in items:
            price = item.get("price", 0.0)
            quantity = item.get("quantity", 1)
            if not validate_amount(price):
                raise ValueError(f"Invalid price: {price}")
            subtotal += price * quantity

        total = subtotal * (1 - discount) * (1 + self.tax_rate)
        return round_currency(total)

    def calculate_item_total(self, price: float, quantity: int) -> float:
        """Calculate total for a single line item without discount or tax."""
        if not validate_amount(price):
            raise ValueError(f"Invalid price: {price}")
        return round_currency(price * quantity)

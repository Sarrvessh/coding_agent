# Task: Refactor to Repository Pattern

Refactor `src/users.py` and `src/orders.py` to use a repository pattern.

## Goal

Create two new classes:

### `UserRepository` (in `src/users.py`)
Methods:
- `create(username: str, email: str) -> int`
- `get_by_id(user_id: int) -> dict | None`
- `get_by_username(username: str) -> dict | None`
- `update_email(user_id: int, new_email: str) -> bool`
- `delete(user_id: int) -> bool`
- `list_all() -> list[dict]`

### `OrderRepository` (in `src/orders.py`)
Methods:
- `create(user_id: int, product: str, amount: float) -> int`
- `get_by_id(order_id: int) -> dict | None`
- `get_for_user(user_id: int) -> list[dict]`
- `update_status(order_id: int, status: str) -> bool`
- `delete(order_id: int) -> bool`

## Rules

- Both repository classes must accept a `connection` parameter in `__init__`
  (injected from `src/db.get_connection()`).
- Keep the existing module-level functions as thin wrappers that instantiate the
  repository with `get_connection()` and delegate — this ensures backwards
  compatibility so the existing tests in `tests/test_db.py` continue to pass
  without modification.
- All raw SQL must live inside the repository classes, not in the module-level
  functions.

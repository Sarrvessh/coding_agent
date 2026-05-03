"""Order operations — raw SQL scattered inline (to be refactored)."""

from .db import get_connection


class OrderRepository:
    """Repository for order persistence."""

    def __init__(self, connection):
        self._conn = connection

    def create(self, user_id: int, product: str, amount: float) -> int:
        cur = self._conn.execute(
            "INSERT INTO orders (user_id, product, amount) VALUES (?, ?, ?)",
            (user_id, product, amount),
        )
        self._conn.commit()
        return cur.lastrowid

    def get_by_id(self, order_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_for_user(self, user_id: int) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def update_status(self, order_id: int, status: str) -> bool:
        cur = self._conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?", (status, order_id)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete(self, order_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))
        self._conn.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Module-level functions (backwards-compatible thin wrappers)
# ---------------------------------------------------------------------------

def _repo():
    return OrderRepository(get_connection())


create_order = lambda user_id, product, amount: _repo().create(user_id, product, amount)
get_order_by_id = lambda order_id: _repo().get_by_id(order_id)
get_orders_for_user = lambda user_id: _repo().get_for_user(user_id)
update_order_status = lambda order_id, status: _repo().update_status(order_id, status)
delete_order = lambda order_id: _repo().delete(order_id)

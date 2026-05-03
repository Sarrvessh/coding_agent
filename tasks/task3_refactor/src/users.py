"""User operations — raw SQL scattered inline (to be refactored)."""

from .db import get_connection


class UserRepository:
    """Repository for user persistence."""

    def __init__(self, connection):
        self._conn = connection

    def create(self, username: str, email: str) -> int:
        cur = self._conn.execute(
            "INSERT INTO users (username, email) VALUES (?, ?)", (username, email)
        )
        self._conn.commit()
        return cur.lastrowid

    def get_by_id(self, user_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_by_username(self, username: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        return dict(row) if row else None

    def update_email(self, user_id: int, new_email: str) -> bool:
        cur = self._conn.execute(
            "UPDATE users SET email = ? WHERE id = ?", (new_email, user_id)
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete(self, user_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def list_all(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Module-level functions (backwards-compatible thin wrappers)
# ---------------------------------------------------------------------------

def _repo():
    return UserRepository(get_connection())


create_user = lambda username, email: _repo().create(username, email)
get_user_by_id = lambda user_id: _repo().get_by_id(user_id)
get_user_by_username = lambda username: _repo().get_by_username(username)
update_user_email = lambda user_id, new_email: _repo().update_email(user_id, new_email)
delete_user = lambda user_id: _repo().delete(user_id)
list_users = lambda: _repo().list_all()

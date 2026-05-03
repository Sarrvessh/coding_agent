"""Integration tests for user and order operations — currently passing."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from src.db import reset_connection
from src.users import (
    create_user, get_user_by_id, get_user_by_username,
    update_user_email, delete_user, list_users,
)
from src.orders import (
    create_order, get_order_by_id, get_orders_for_user,
    update_order_status, delete_order,
)


@pytest.fixture(autouse=True)
def fresh_db():
    """Reset to a clean in-memory DB before each test."""
    reset_connection(":memory:")
    yield
    reset_connection(":memory:")


def test_create_and_retrieve_user():
    uid = create_user("alice", "alice@example.com")
    assert uid is not None and uid > 0
    user = get_user_by_id(uid)
    assert user["username"] == "alice"
    assert user["email"] == "alice@example.com"


def test_get_user_by_username():
    create_user("bob", "bob@example.com")
    user = get_user_by_username("bob")
    assert user is not None
    assert user["email"] == "bob@example.com"


def test_update_user_email():
    uid = create_user("charlie", "old@example.com")
    result = update_user_email(uid, "new@example.com")
    assert result is True
    user = get_user_by_id(uid)
    assert user["email"] == "new@example.com"


def test_delete_user():
    uid = create_user("dave", "dave@example.com")
    result = delete_user(uid)
    assert result is True
    assert get_user_by_id(uid) is None


def test_list_users():
    create_user("user1", "u1@example.com")
    create_user("user2", "u2@example.com")
    users = list_users()
    assert len(users) == 2
    assert users[0]["username"] == "user1"


def test_create_and_retrieve_order():
    uid = create_user("alice", "alice@example.com")
    oid = create_order(uid, "Widget", 29.99)
    assert oid is not None and oid > 0
    order = get_order_by_id(oid)
    assert order["product"] == "Widget"
    assert order["amount"] == 29.99
    assert order["status"] == "pending"


def test_get_orders_for_user():
    uid = create_user("alice", "alice@example.com")
    create_order(uid, "Widget", 29.99)
    create_order(uid, "Gadget", 49.99)
    orders = get_orders_for_user(uid)
    assert len(orders) == 2
    products = {o["product"] for o in orders}
    assert products == {"Widget", "Gadget"}


def test_update_order_status():
    uid = create_user("alice", "alice@example.com")
    oid = create_order(uid, "Widget", 29.99)
    result = update_order_status(oid, "shipped")
    assert result is True
    order = get_order_by_id(oid)
    assert order["status"] == "shipped"


def test_delete_order():
    uid = create_user("alice", "alice@example.com")
    oid = create_order(uid, "Widget", 29.99)
    result = delete_order(oid)
    assert result is True
    assert get_order_by_id(oid) is None

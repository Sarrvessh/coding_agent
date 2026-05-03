"""Tests for existing auth logic — these currently pass."""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.auth import login, verify_token, create_token
from src.middleware import Middleware, Request


def test_login_valid_credentials():
    token = login("alice", "password123")
    assert token is not None
    assert len(token.split(".")) == 3


def test_login_invalid_credentials():
    token = login("alice", "wrongpassword")
    assert token is None


def test_verify_token_valid():
    token = create_token("alice")
    payload = verify_token(token)
    assert payload is not None
    assert payload["sub"] == "alice"


def test_middleware_blocks_unauthenticated():
    mw = Middleware()
    req = Request(path="/api/data", headers={})
    response = mw.process(req)
    assert response is not None
    assert response.status == 401


def test_middleware_allows_public_paths():
    mw = Middleware()
    req = Request(path="/health")
    response = mw.process(req)
    assert response is None  # allowed through

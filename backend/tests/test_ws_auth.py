"""
The scrape-stream WebSocket authenticates with its first message, never the URL
(issue #14). Real tokens from local Supabase; seed.sql's NVDA is already
scraped, so an authenticated client gets "done" straight away.
"""

import pytest
from starlette.websockets import WebSocketDisconnect

import routers.research as research
from tests.helpers import client_for, make_token, token_for

URL = "/api/research/nvda/scrape-stream"
OTHER_SECRET = "some-other-secret-that-is-32-bytes-long"


@pytest.fixture
def client():
    return client_for(research.router)


@pytest.fixture
def good() -> str:
    return token_for("viewer")


def expect_refused(ws, detail):
    assert ws.receive_json() == {"stage": "error", "detail": detail}
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == research.WS_POLICY_VIOLATION


def test_auth_message_with_a_valid_token_streams(client, good):
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "auth", "token": good})
        assert ws.receive_json()["stage"] == "done"


def test_invalid_token_is_refused(client):
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "auth", "token": make_token(secret=OTHER_SECRET)})
        expect_refused(ws, "Invalid or expired token")


@pytest.mark.parametrize("first_message", [
    lambda t: {"token": t},                    # no type
    lambda t: {"type": "hello", "token": t},   # wrong type
    {"type": "auth"},                   # no token
    {"type": "auth", "token": ""},
    {"type": "auth", "token": 123},
    lambda t: ["auth", t],                     # not an object
])
def test_malformed_auth_message_is_refused(client, good, first_message):
    with client.websocket_connect(URL) as ws:
        ws.send_json(first_message(good) if callable(first_message) else first_message)
        expect_refused(ws, "Expected an auth message with a token")


@pytest.mark.parametrize("send", [
    lambda ws: ws.send_text("not json"),
    lambda ws: ws.send_bytes(b"\x00\x01"),
])
def test_non_json_first_message_is_refused(client, send):
    with client.websocket_connect(URL) as ws:
        send(ws)
        expect_refused(ws, "Expected an auth message with a token")


def test_token_in_the_url_is_ignored(client, good, monkeypatch):
    monkeypatch.setattr(research, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(f"{URL}?token={good}") as ws:
        expect_refused(ws, "Expected an auth message with a token")


def test_silent_client_is_closed_after_the_timeout(client, monkeypatch):
    monkeypatch.setattr(research, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(URL) as ws:
        expect_refused(ws, "Expected an auth message with a token")

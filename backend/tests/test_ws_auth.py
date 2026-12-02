"""
The scrape-stream WebSocket authenticates with its first message, never the URL
(issue #14). Token verification and the DB are faked.
"""

import jwt as pyjwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import routers.research as research

GOOD = "good-token"
URL = "/api/research/nvda/scrape-stream"


def fake_verify(token):
    if token != GOOD:
        raise pyjwt.InvalidTokenError("bad")
    return {"sub": "u1", "email": "a@kancil.test"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(research, "verify_token", fake_verify)
    # A ticker that's already ready: an authenticated client gets "done" straight away
    monkeypatch.setattr(research.db, "get_tracked_ticker",
                        lambda t: {"ticker": t, "sentiment_ready": True})
    app = FastAPI()
    app.include_router(research.router)
    return TestClient(app)


def expect_refused(ws, detail):
    assert ws.receive_json() == {"stage": "error", "detail": detail}
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == research.WS_POLICY_VIOLATION


def test_auth_message_with_a_valid_token_streams(client):
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "auth", "token": GOOD})
        assert ws.receive_json()["stage"] == "done"


def test_invalid_token_is_refused(client):
    with client.websocket_connect(URL) as ws:
        ws.send_json({"type": "auth", "token": "forged"})
        expect_refused(ws, "Invalid or expired token")


@pytest.mark.parametrize("first_message", [
    {"token": GOOD},                    # no type
    {"type": "hello", "token": GOOD},   # wrong type
    {"type": "auth"},                   # no token
    {"type": "auth", "token": ""},
    {"type": "auth", "token": 123},
    ["auth", GOOD],                     # not an object
])
def test_malformed_auth_message_is_refused(client, first_message):
    with client.websocket_connect(URL) as ws:
        ws.send_json(first_message)
        expect_refused(ws, "Expected an auth message with a token")


@pytest.mark.parametrize("send", [
    lambda ws: ws.send_text("not json"),
    lambda ws: ws.send_bytes(b"\x00\x01"),
])
def test_non_json_first_message_is_refused(client, send):
    with client.websocket_connect(URL) as ws:
        send(ws)
        expect_refused(ws, "Expected an auth message with a token")


def test_token_in_the_url_is_ignored(client, monkeypatch):
    monkeypatch.setattr(research, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(f"{URL}?token={GOOD}") as ws:
        expect_refused(ws, "Expected an auth message with a token")


def test_silent_client_is_closed_after_the_timeout(client, monkeypatch):
    monkeypatch.setattr(research, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(URL) as ws:
        expect_refused(ws, "Expected an auth message with a token")

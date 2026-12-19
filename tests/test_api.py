from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tycho.server.api import build_bridge_api
from tycho.server.gateway import EventGateway
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget


async def _stub_handler(event: AgentEvent) -> AgentReply:
    return AgentReply(
        event_id=event.event_id,
        text=f"bridge-ok: {event.text}",
        brain_used=BrainTarget.OLLAMA,
        latency_ms=12,
    )


def test_bridge_health_and_post_events() -> None:
    gateway = EventGateway(handler=_stub_handler, allowed_user_ids=frozenset({101}))
    api = build_bridge_api(gateway)

    with TestClient(api) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        ok = client.post("/events", json={"user_id": "101", "text": "hello hud"})
        assert ok.status_code == 200
        assert ok.json()["text"] == "bridge-ok: hello hud"

        blocked = client.post("/events", json={"user_id": "999", "text": "intruder"})
        assert blocked.status_code == 403


def test_bridge_websocket_roundtrip() -> None:
    gateway = EventGateway(handler=_stub_handler, allowed_user_ids=frozenset({101}))
    api = build_bridge_api(gateway)

    with TestClient(api) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"user_id": "101", "text": "voice ping"})
        data = ws.receive_json()
        assert data["text"] == "bridge-ok: voice ping"
        assert data["brain_used"] == "ollama"


def test_core_rejects_untrusted_host_and_browser_websocket() -> None:
    gateway = EventGateway(handler=_stub_handler, allowed_user_ids=frozenset({101}))
    with TestClient(build_bridge_api(gateway)) as client:
        assert client.get("/telemetry", headers={"Host": "untrusted.example"}).status_code == 400
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            client.websocket_connect("/ws", headers={"Origin": "https://untrusted.example"}),
        ):
            pytest.fail("Browser connections must go through the local HUD")
        assert exc.value.code == 1008

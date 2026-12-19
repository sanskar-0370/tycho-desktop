from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.server.api import build_bridge_api
from tycho.server.gateway import EventGateway
from tycho.server.memory import MemoryStore
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget


def test_real_store_search_and_recent_are_user_scoped(tmp_path: Path) -> None:
    async def unused(event: AgentEvent) -> AgentReply:
        raise AssertionError("Memory lookup must not invoke the model")

    memory = MemoryStore(tmp_path / "history.db")
    memory.add_message("101", "desktop", "user", "meeting notes")
    memory.add_message("102", "telegram", "user", "other notes")
    assert memory.available()
    gateway = EventGateway(handler=unused, allowed_user_ids=frozenset({101}))
    with TestClient(build_bridge_api(gateway, memory)) as client:
        for query in ("", "notes"):
            for uid in ("102", "0102"):
                assert client.get(f"/memory/search?user_id={uid}&q={query}").status_code == 403
            rows = client.get(f"/memory/search?user_id=101&q={query}").json()["results"]
            assert [row["content"] for row in rows] == ["meeting notes"]


class _FakeMemory:
    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        return [
            {
                "role": "user",
                "content": f"Lenovo server IP is 192.0.2.10 (matched {query})",
                "created_at": "2026-12-12 01:00",
            }
        ][:limit]

    def recent(self, limit: int = 12) -> list[dict[str, Any]]:
        return [{"role": "assistant", "content": "Systems online.", "created_at": "2026-12-12"}][
            :limit
        ]


def test_core_and_desktop_memory_search() -> None:
    async def _stub(event: AgentEvent) -> AgentReply:
        return AgentReply(event_id=event.event_id, text="ok", brain_used=BrainTarget.OLLAMA)

    gw = EventGateway(handler=_stub, allowed_user_ids=frozenset({101}))
    with TestClient(build_bridge_api(gw, memory=_FakeMemory())) as core_client:
        res = core_client.get("/memory/search", params={"q": "lenovo", "limit": 5})
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert "192.0.2.10" in body["results"][0]["content"]

    def _mock_core(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/memory/search":
            assert request.url.params["user_id"] == "101"
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "query": "lenovo",
                    "results": [
                        {
                            "role": "user",
                            "content": "Lenovo server IP is 192.0.2.10",
                            "created_at": "2026-12-12",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        telegram_allowed_user_ids="101",
        tycho_core_url="http://192.0.2.10:8765",
    )
    bridge = CoreBridgeClient(
        settings,
        client=httpx.AsyncClient(transport=httpx.MockTransport(_mock_core)),
    )
    app = build_desktop_app(
        settings,
        bridge,
        KillSwitch(),
        execute_reflexes=False,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client:
        api_res = client.get("/api/memory/search", params={"q": "lenovo"}).json()
        assert api_res["online"] is True
        assert "192.0.2.10" in api_res["results"][0]["content"]

        with client.websocket_connect("/ws") as ws:
            ws.receive_json()  # initial state
            ws.send_json({"type": "search_memory", "query": "lenovo"})
            msg = ws.receive_json()
            assert msg["type"] == "memory_results"
            assert msg["online"] is True
            assert len(msg["results"]) == 1

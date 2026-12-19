from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.telemetry import (
    get_local_telemetry,
    get_top_processes,
    parse_nvidia_smi_output,
    terminate_user_process,
)
from tycho.server.api import build_bridge_api
from tycho.server.gateway import EventGateway
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget


def test_parse_nvidia_smi_output() -> None:
    parsed = parse_nvidia_smi_output("42, 3120, 6144, 63\n")
    assert parsed["available"] is True
    assert parsed["util_percent"] == 42
    assert parsed["vram_used_mb"] == 3120
    assert parsed["vram_total_mb"] == 6144
    assert parsed["temp_c"] == 63

    empty = parse_nvidia_smi_output("")
    assert empty["available"] is False


def test_local_telemetry_fields() -> None:
    stats = get_local_telemetry()
    assert "cpu_percent" in stats
    assert "ram_percent" in stats
    assert stats["ram_total_gb"] > 0
    assert "gpu" in stats


def test_core_and_desktop_telemetry_endpoints() -> None:
    async def _stub(event: AgentEvent) -> AgentReply:
        return AgentReply(event_id=event.event_id, text="ok", brain_used=BrainTarget.OLLAMA)

    gw = EventGateway(handler=_stub, allowed_user_ids=frozenset({101}))
    with TestClient(build_bridge_api(gw)) as core_client:
        res = core_client.get("/telemetry")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["metrics"]["disk_total_gb"] > 0

    def _mock_core(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/telemetry":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "metrics": {
                        "os": "Linux",
                        "machine": "x86_64",
                        "disk_free_gb": 710.5,
                        "disk_total_gb": 913.3,
                    },
                    "docker": ["tycho-core: Up 2 hours", "syncthing: Up 3 days"],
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
        data = client.get("/api/telemetry").json()
        assert data["lenovo"]["online"] is True
        assert data["lenovo"]["metrics"]["os"] == "Linux"
        assert len(data["lenovo"]["docker"]) == 2


def test_process_explorer_and_protection() -> None:
    procs = get_top_processes(limit=5, sort_by="ram")
    assert isinstance(procs, list)
    if procs:
        assert "pid" in procs[0] and "ram_mb" in procs[0]

    blocked = terminate_user_process(4)
    assert blocked["ok"] is False
    assert "protected" in blocked["message"].lower()

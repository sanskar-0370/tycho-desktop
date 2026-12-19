from __future__ import annotations

from fastapi.testclient import TestClient

from tycho.server.api import build_bridge_api
from tycho.server.gateway import EventGateway
from tycho.server.scheduler import build_morning_digest
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget


def test_telemetry_includes_cpu_and_ram() -> None:
    async def _stub(event: AgentEvent) -> AgentReply:
        return AgentReply(event_id=event.event_id, text="ok", brain_used=BrainTarget.OLLAMA)

    gw = EventGateway(handler=_stub, allowed_user_ids=frozenset({101}))
    with TestClient(build_bridge_api(gw)) as client:
        res = client.get("/telemetry")
        assert res.status_code == 200
        metrics = res.json()["metrics"]
        assert "cpu_percent" in metrics
        assert "ram_total_gb" in metrics
        assert "ram_percent" in metrics


def test_morning_digest_formatting() -> None:
    digest = build_morning_digest(
        {
            "cpu_percent": 14.2,
            "ram_used_gb": 3.1,
            "ram_total_gb": 15.4,
            "ram_percent": 20.1,
            "disk_free_gb": 850.0,
            "disk_total_gb": 913.3,
        },
        docker=["tycho-core (Up 2 days)"],
        pending_approvals=0,
    )
    assert "TYCHO Morning Digest" in digest
    assert "3.1/15.4 GB" in digest
    assert "1 active" in digest

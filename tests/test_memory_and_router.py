from __future__ import annotations

from pathlib import Path

import httpx

from tycho.server.memory import MemoryStore
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, BrainTarget, EventType, NodeSource
from tycho.shared.router import ModelRouter


def test_memory_store_fts_search_and_compaction(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.db")
    store.add_message("u1", "telegram", "user", "My Lenovo server runs Ubuntu and Docker")
    store.add_message("u1", "telegram", "assistant", "Got it, saved your server stack.")

    hits = store.search("u1", "Lenovo Docker")
    assert len(hits) == 1
    assert "Ubuntu" in hits[0].content

    for i in range(6):
        store.add_message("u1", "telegram", "user", f"extra note {i}")

    compacted = store.compact_if_needed("u1", max_messages=5, keep_recent=3)
    assert compacted == 5
    assert len(store.recent_messages("u1", limit=10)) == 3
    assert "Lenovo server" in store.get_summary("u1")


async def test_router_uses_ollama_and_falls_back_cleanly() -> None:
    def _ollama_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": "RTX 4050 online."}})

    settings = TychoSettings(_env_file=None)  # type: ignore[call-arg]
    event = AgentEvent(
        source=NodeSource.TELEGRAM,
        event_type=EventType.USER_MESSAGE,
        user_id="u1",
        text="Are you online?",
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ollama_ok)) as client:
        router = ModelRouter(settings, client=client)
        reply = await router.generate(event, history=[])
        assert reply.brain_used is BrainTarget.OLLAMA
        assert reply.text == "RTX 4050 online."

    def _all_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_all_down)) as client:
        router = ModelRouter(settings, client=client)
        reply = await router.generate(event, history=[])
        assert reply.brain_used is BrainTarget.AUTO
        assert "unreachable" in reply.text

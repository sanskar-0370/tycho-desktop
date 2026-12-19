from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget

logger = logging.getLogger(__name__)

_CODE_KEYWORDS = ("python", "code", "bug", "traceback", "sql", "docker", "bash", "regex")


class ModelRouter:
    def __init__(
        self,
        settings: TychoSettings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    def _select_ollama_model(self, text: str) -> str:
        lowered = text.lower()
        if any(word in lowered for word in _CODE_KEYWORDS):
            return self._settings.ollama_coder_model
        return self._settings.ollama_default_model

    async def generate(
        self,
        event: AgentEvent,
        history: list[dict[str, str]],
        summary: str = "",
    ) -> AgentReply:
        started = time.perf_counter()
        system_prompt = (
            "You are Tycho, a concise, sharp personal AI agent. "
            "Give direct, practical answers."
        )
        if summary:
            system_prompt = f"{system_prompt}\n\nEarlier context summary:\n{summary}"

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            *history,
            {"role": "user", "content": event.text},
        ]

        if event.brain in (BrainTarget.AUTO, BrainTarget.OLLAMA):
            ollama_text = await self._call_ollama(messages, event.text)
            if ollama_text is not None:
                return AgentReply(
                    event_id=event.event_id,
                    text=ollama_text,
                    brain_used=BrainTarget.OLLAMA,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )

        if event.brain != BrainTarget.OLLAMA and self._settings.gemini_api_key.strip():
            gemini_text = await self._call_gemini(system_prompt, history, event.text)
            if gemini_text is not None:
                return AgentReply(
                    event_id=event.event_id,
                    text=gemini_text,
                    brain_used=BrainTarget.GEMINI,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )

        return AgentReply(
            event_id=event.event_id,
            text="The selected model service is currently unreachable.",
            brain_used=BrainTarget.AUTO,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    async def _call_ollama(
        self,
        messages: list[dict[str, str]],
        user_text: str,
    ) -> str | None:
        model = self._select_ollama_model(user_text)
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 1.0,
                "top_p": 0.95,
                "top_k": 64,
                "num_ctx": 2048,
            },
        }
        try:
            if self._client is not None:
                resp = await self._client.post(url, json=payload, timeout=120.0)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(url, json=payload, timeout=120.0)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            content = str(data.get("message", {}).get("content", "")).strip()
            return content or None
        except Exception as exc:
            logger.warning("Ollama call failed (%s): %s", model, exc)
            return None

    async def _call_gemini(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_text: str,
    ) -> str | None:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash:generateContent"
        )
        transcript = "\n".join(f"{m['role']}: {m['content']}" for m in history[-8:])
        prompt = f"{system_prompt}\n\n{transcript}\nuser: {user_text}".strip()
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        try:
            if self._client is not None:
                resp = await self._client.post(
                    url,
                    headers={"x-goog-api-key": self._settings.gemini_api_key},
                    json=payload,
                    timeout=30.0,
                )
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(
                        url,
                        headers={"x-goog-api-key": self._settings.gemini_api_key},
                        json=payload,
                        timeout=30.0,
                    )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(str(p.get("text", "")) for p in parts).strip()
            return text or None
        except Exception as exc:
            logger.warning("Gemini fallback failed: %s", exc)
            return None

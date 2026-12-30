from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Coroutine
from itertools import cycle
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tycho.desktop.audio.stt import VoiceListener, is_wake_phrase, strip_wake_phrase
from tycho.desktop.audio.tts import VoiceSynthesizer, play_wake_chime
from tycho.desktop.audio.voice import NeuralVoice
from tycho.desktop.audio.wake import WakeWordDaemon
from tycho.desktop.capsule import Capsule
from tycho.desktop.control.desktop_agent import DesktopAgent, is_agent_task, normalize_request
from tycho.desktop.control.reflexes import KillSwitch, handle_reflex
from tycho.desktop.control.vision_loop import (
    VisionControlLoop,
    extract_control_goal,
    is_desktop_control_trigger,
    is_voice_abort,
)
from tycho.desktop.control.workflows import PRIVATE, SECRET, plan, uses_screen
from tycho.desktop.control.youtube import youtube_request
from tycho.desktop.hud.services import Emit, Payload, Review, model_status, sample
from tycho.desktop.launcher import exit_hud_fullscreen, minimize_hud, restore_skydive, show_hud
from tycho.desktop.shortcuts import PREFS, Shortcuts, validate
from tycho.desktop.telemetry import (
    ResourceMonitor,
    describe_resources,
    get_gpu_telemetry,
    get_local_telemetry,
    get_top_processes,
    terminate_user_process,
)
from tycho.desktop.vision.camera import PrivacyGazeTracker
from tycho.desktop.vision.reading import read_screen
from tycho.desktop.vision.screen import analyze_screen, is_screen_vision_trigger
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, BrainTarget, EventType, NodeSource
from tycho.shared.router import ModelRouter

logger = logging.getLogger(__name__)


def is_session_end(text: str) -> bool:
    """Only standalone dismissal requests, never dictation or part of a goal."""
    return bool(
        re.fullmatch(
            r"(?:(?:end|close|finish) (?:(?:this|the|my) )?(?:skydive )?session|"
            r"(?:close|dismiss|hide) (?:skydive|(?:the )?(?:tycho )?capsule))"
            r"(?:,? please)?[.!?]*",
            normalize_request(text),
            re.I,
        )
    )


_HUD_HTML_PATH = Path(__file__).resolve().parent / "hud" / "index.html"
GREETINGS = ("Ready.", "Yes?", "Listening.")


class CoreBridgeClient:
    def __init__(
        self,
        settings: TychoSettings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    async def send_command(
        self,
        user_id: str,
        text: str,
        brain: BrainTarget = BrainTarget.AUTO,
        source: NodeSource = NodeSource.DESKTOP_HUD,
    ) -> dict[str, Any]:
        url = f"{self._settings.tycho_core_url.rstrip('/')}/events"
        payload = {
            "user_id": user_id,
            "text": text,
            "source": source.value,
            "brain": brain.value,
        }
        try:
            if self._client is not None:
                resp = await self._client.post(url, json=payload, timeout=120.0)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(
                        url, json=payload, timeout=httpx.Timeout(120, connect=2.5)
                    )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        except Exception as exc:
            logger.warning("Tycho Core bridge call failed (%s): %s", url, exc)
            return {
                "event_id": "offline",
                "text": f"Tycho Core ({self._settings.tycho_core_url}) is currently unreachable.",
                "brain_used": "offline",
                "latency_ms": 0,
            }

    async def search_memory(self, query: str = "", limit: int = 12) -> dict[str, Any]:
        url = f"{self._settings.tycho_core_url.rstrip('/')}/memory/search"
        params: dict[str, str | int] = {
            "q": query,
            "limit": limit,
            "user_id": min(self._settings.allowed_user_ids, default=0),
        }
        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, timeout=5.0)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.get(url, params=params, timeout=5.0)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            if data.get("status", "ok") != "ok":
                return {"online": False, "results": [], "error": "Memory is unavailable."}
            return {
                "online": True,
                "query": query,
                "results": data.get("results", []),
            }
        except Exception as exc:
            logger.warning("Core memory search failed (%s): %s", url, exc)
            return {
                "online": False,
                "query": query,
                "results": [],
                "error": "Unable to reach shared memory on Lenovo Core.",
            }

    async def fetch_core_status(self) -> dict[str, Any]:
        base = self._settings.tycho_core_url.rstrip("/")
        started = time.perf_counter()
        try:
            if self._client is not None:
                resp = await self._client.get(f"{base}/telemetry", timeout=3.0)
                if resp.status_code == 404:
                    resp = await self._client.get(f"{base}/health", timeout=3.0)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.get(f"{base}/telemetry", timeout=3.0)
                    if resp.status_code == 404:
                        resp = await client.get(f"{base}/health", timeout=3.0)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            latency_ms = int((time.perf_counter() - started) * 1000)
            return {
                "online": True,
                "url": base,
                "latency_ms": latency_ms,
                "metrics": data.get("metrics"),
                "memory": data.get("memory"),
                "docker": data.get("docker", []),
            }
        except Exception:
            return {
                "online": False,
                "url": base,
                "latency_ms": 0,
                "metrics": None,
                "docker": [],
            }


def build_desktop_app(
    settings: TychoSettings,
    bridge_client: CoreBridgeClient,
    kill_switch: KillSwitch,
    *,
    execute_reflexes: bool = True,
    synthesizer: VoiceSynthesizer | None = None,
    listener: VoiceListener | None = None,
    enable_voice_by_default: bool = True,
    telemetry_interval_s: float = 2.5,
    enable_wake_daemon: bool = False,
    open_capsule: bool = False,
    popup_on_wake: bool = False,
    follow_up_seconds: float = 0,
    shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    loop: asyncio.AbstractEventLoop | None = None
    clients = asyncio.Event()
    screen_lock = asyncio.Lock()
    monitor = ResourceMonitor()
    launch_lock = asyncio.Lock()
    disconnected = asyncio.Event()
    samples: Payload = {}
    active_sockets: set[WebSocket] = set()
    live: set[WebSocket] = set()
    skydive_clients: set[WebSocket] = set()
    jobs: set[asyncio.Task[None]] = set()
    pending: deque[tuple[str, NodeSource]] = deque(maxlen=4)
    greetings = cycle(GREETINGS)
    cancel_follow_up = threading.Event()
    speech_lock = asyncio.Lock()
    generation = 0
    speaking_event = threading.Event()
    voice_wake = enable_wake_daemon and not settings.tycho_voice_on_demand
    tts = synthesizer or VoiceSynthesizer(
        speaking_event=speaking_event, neural=NeuralVoice.installed()
    )
    stt = listener or VoiceListener(
        speaking_event=speaking_event, idle_unload_s=0 if voice_wake else 120
    )
    local_router = ModelRouter(
        settings.model_copy(
            update={
                "ollama_coder_model": settings.ollama_default_model,
                "ollama_base_url": "http://127.0.0.1:11434",
            }
        )
    )
    gaze_tracker = PrivacyGazeTracker()
    screen_settings = settings.model_copy(update={"ollama_base_url": "http://127.0.0.1:11434"})
    default_user_id = str(min(settings.allowed_user_ids, default=0))
    state: Payload = {
        "camera_enabled": False,
        "voice_enabled": enable_voice_by_default,
        "theme": "amber",
        "wake_enabled": voice_wake,
        "can_exit": shutdown is not None,
        "listening": False,
        "follow_up": False,
        "greeting": None,
        "privacy": False,
        "mode": None,
        "model": settings.ollama_default_model,
        "core_url": settings.tycho_core_url,
        "task": None,
        "queue": [],
        "speaking": False,
        "dry_run": not execute_reflexes,
        "hands_free": settings.tycho_hands_free and execute_reflexes,
    }

    async def _broadcast(payload: Payload, *, extended: bool = False) -> None:
        capsule.post(payload)
        for ws in tuple(live if extended else active_sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                active_sockets.discard(ws)
                live.discard(ws)

    async def _event(payload: Payload) -> None:
        await _broadcast(payload, extended=True)

    async def _publish_sample(payload: Payload) -> None:
        samples.update(payload)
        await _event(payload)

    def _spawn(coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro)
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    async def _end_session() -> None:
        # Close command surfaces only. Leave completed playback and Tycho running.
        _stop(pause_video=False)
        capsule.post({"type": "hide"})
        for ws in tuple(skydive_clients):
            with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                await ws.send_json({"type": "session_ended"})
        await _event({"type": "state", "queue": []})

    async def _capsule_action(action: str, value: str) -> None:
        if action == "desktop":
            await asyncio.to_thread(show_hud)
        elif action in ("yes", "no"):
            review.resolve(value, action == "yes")
        elif action == "close":
            await _end_session()
        elif action == "toggle" and (
            not capsule.visible
            or not (state["listening"] or state["task"] or state["speaking"] or review.pending)
        ):
            if not capsule.visible and not capsule.show():
                await asyncio.to_thread(show_hud)
                return
            if review.pending:
                capsule.post({"type": "review", "pending": review.pending})
            elif state["privacy"] or state["task"] or state["speaking"]:
                capsule.post({"type": "idle"})
            else:
                await _voice_turn("", BrainTarget.AUTO, _broadcast, manual=True)
        elif action in ("toggle", "cancel"):
            _stop()
            await _broadcast(_reply("reflex", "Cancelled.", "local", "stopped"))
        elif action in ("typing", "text") and not review.pending:
            if state["listening"]:
                _stop(pause_video=False)
            capsule.post({"type": "idle"})
            if action == "text" and value:
                await _command(value, BrainTarget.AUTO, NodeSource.DESKTOP_HUD, _broadcast)

    def _dispatch(action: str, value: str = "") -> None:
        current = loop
        if current and current.is_running():
            current.call_soon_threadsafe(lambda: _spawn(_capsule_action(action, value)))

    capsule = Capsule(_dispatch)
    shortcuts = Shortcuts(lambda: _dispatch("toggle"), lambda: _dispatch("desktop"))

    async def _monitor() -> None:
        last = None
        while True:
            mic = bool(stt.microphone_ready.is_set()) and not state["privacy"]
            if mic != last:
                await _event({"type": "state", "mic_active": mic})
                last = mic
            if capsule.visible:
                capsule.level = stt.level
            await asyncio.sleep(0.08 if capsule.visible else 0.4)

    review = Review(_event)

    async def _release_idle_voice(voice: NeuralVoice) -> None:
        while True:
            await asyncio.sleep(30)
            await asyncio.to_thread(voice.release_idle)

    def _approve(tool: str, args: Payload) -> bool:
        current = loop
        if (
            not current
            or not current.is_running()
            or kill_switch.is_triggered()
            or not (live or capsule.visible)
        ):
            return False
        future = asyncio.run_coroutine_threadsafe(review.request(tool, args), current)
        try:
            return future.result(timeout=95)
        except TimeoutError:
            future.cancel()
            return False

    vision_loop = VisionControlLoop(screen_settings, kill_switch, approve=_approve)
    desktop_agent = DesktopAgent(settings, kill_switch, approve=_approve)

    def _on_wake(inline_command: str) -> None:
        current = loop
        if is_voice_abort(inline_command) and (capsule.visible or state["privacy"]):
            _dispatch("cancel")
            return
        if current is None or not current.is_running() or state["privacy"]:
            wake_daemon.resume()
            return
        asyncio.run_coroutine_threadsafe(_handle_wake(inline_command), current)

    wake_daemon = WakeWordDaemon(
        stt,
        speaking_event,
        _on_wake,
        shortcuts=shortcuts,
        enable_voice_wake=voice_wake,
        abort_active=lambda text: (
            (bool(capsule.visible or skydive_clients) and is_session_end(text))
            or (
                is_voice_abort(text)
                and (
                    state["task"] is not None
                    or review.pending is not None
                    or bool(state["listening"])
                    or capsule.visible
                    or bool(state["speaking"])
                    or bool(state.get("capture"))
                )
            )
        ),
    )

    def _playback(active: bool) -> None:
        state["speaking"] = active
        _spawn(_event({"type": "state", "speaking": active}))

    tts.on_playback = _playback

    async def _chime() -> None:
        turn = generation
        async with speech_lock:
            if turn != generation or state["privacy"]:
                return
            speaking_event.set()
            try:
                await asyncio.to_thread(play_wake_chime)
            finally:
                speaking_event.clear()

    async def _speak(out: Payload) -> None:
        if not state["voice_enabled"] or state["privacy"] or not out.get("text"):
            return
        turn = generation
        async with speech_lock:
            if turn == generation and not state["privacy"] and state["voice_enabled"]:
                if out.get("source") in {"greeting", "agent", "reflex", "vision", "local"}:
                    await tts.speak(str(out["text"]), local=True)
                else:
                    await tts.speak(str(out["text"]))

    def _stop(*, pause_video: bool = True) -> None:
        nonlocal generation
        generation += 1
        cancel_follow_up.set()
        if state["listening"]:
            stt.interrupt.set()
        tts.interrupt()
        pending.clear()
        state["queue"] = []
        review.cancel()
        vision_loop.abort()
        desktop_agent.abort()
        if pause_video:
            desktop_agent.youtube.pause()

    async def _local_stats() -> Payload:
        data = await asyncio.to_thread(get_local_telemetry, include_gpu=False)
        monitor.observe(data)
        data["gaze"] = gaze_tracker.get_gaze()
        if state["camera_enabled"] and not gaze_tracker.is_running:
            state["camera_enabled"] = False
            await _event({"type": "state", "camera_enabled": False, "error": "Camera unavailable"})
        return data

    @contextlib.asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal loop
        loop = asyncio.get_running_loop()
        async with httpx.AsyncClient(trust_env=False) as http:
            if telemetry_interval_s > 0:
                for name, read, interval in [
                    ("asus", _local_stats, telemetry_interval_s),
                    (
                        "gpu",
                        lambda: asyncio.to_thread(get_gpu_telemetry),
                        max(5, telemetry_interval_s),
                    ),
                    ("lenovo", bridge_client.fetch_core_status, max(5, telemetry_interval_s)),
                    ("ollama", lambda: model_status(settings, http), max(15, telemetry_interval_s)),
                ]:
                    _spawn(sample(name, read, _publish_sample, interval, clients, disconnected))
            try:
                if enable_wake_daemon:
                    wake_daemon.start()
                    _spawn(_monitor())
                    if open_capsule:
                        _spawn(_capsule_action("toggle", ""))
                    if voice_wake and listener is None:
                        _spawn(asyncio.to_thread(stt.warm_up))
                        if state["voice_enabled"] and tts.neural is not None:
                            _spawn(asyncio.to_thread(tts.neural.warm_up, *GREETINGS))
                if synthesizer is None and tts.neural is not None:
                    _spawn(_release_idle_voice(tts.neural))
                yield
            finally:
                loop = None
                review.cancel()
                if state["task"] or state["listening"]:
                    _stop()
                if enable_wake_daemon:
                    wake_daemon.stop()
                await asyncio.to_thread(capsule.close)
                await asyncio.to_thread(desktop_agent.youtube.close)
                await asyncio.to_thread(desktop_agent.browser.close)
                for task in jobs:
                    task.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                if listener is None:
                    await asyncio.to_thread(stt.unload)
                if synthesizer is None and tts.neural is not None:
                    await asyncio.to_thread(tts.neural.release_idle, 0)
                if gaze_tracker.is_running:
                    await asyncio.to_thread(gaze_tracker.stop)

    app = FastAPI(title="Tycho Desktop HUD Node", lifespan=_lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )
    app.mount("/static", StaticFiles(directory=str(_HUD_HTML_PATH.parent)), name="hud-static")

    def _reply(source: str, text: str, brain: str, status: str) -> Payload:
        return {
            "type": "reply",
            "source": source,
            "text": text,
            "brain_used": brain,
            "status": status,
        }

    async def _respond(out: Payload, origin: NodeSource) -> None:
        turn = generation
        if out["status"] in {"executing", "queued", "stopped"}:
            return
        await _speak(out)
        if (
            origin == NodeSource.DESKTOP_VOICE
            and follow_up_seconds > 0
            and turn == generation
            and not state["privacy"]
            and not state["task"]
            and not state["listening"]
            and not pending
            and not review.pending
        ):
            _spawn(_voice_turn("", BrainTarget.AUTO, _broadcast, follow_up=True, expected=turn))

    async def _capture(active: bool) -> None:
        state["capture"] = active
        await _event({"type": "state", "capture": active})
        if active:
            capsule.post(_reply("vision", "Reading your screen…", "local", "executing"))

    async def _start_task(goal: str, origin: NodeSource) -> Payload:
        turn = generation
        async with launch_lock:
            if generation != turn:
                return _reply("agent", "Cancelled.", "desktop-agent", "stopped")
            return await _launch_task(goal, origin)

    async def _launch_task(goal: str, origin: NodeSource) -> Payload:
        media = youtube_request(goal)
        vision = not media and is_desktop_control_trigger(goal) and not plan(goal)
        worker = vision_loop if vision else desktop_agent
        source = "vision" if vision else "agent"
        brain = "gemma4-control" if vision else "desktop-agent"
        if state["task"]:
            if len(pending) == pending.maxlen:
                return _reply(source, "Task queue is full.", brain, "error")
            pending.append((goal, origin))
            state["queue"] = [item[0] for item in pending]
            await _event({"type": "state", "queue": state["queue"]})
            return _reply(source, "Queued.", brain, "queued")

        task_turn = generation
        hidden_window = None

        async def _finish(text: str) -> None:
            while worker.is_running:
                await asyncio.sleep(0.01)
            if vision:
                await _capture(False)
            restore_skydive(hidden_window)
            result = _reply(source, text, brain, worker.outcome)
            await _broadcast(result)
            state["task"] = None
            if pending:
                next_goal, next_origin = pending.popleft()
                state["queue"] = [item[0] for item in pending]
                await _start_task(next_goal, next_origin)
            else:
                await _event({"type": "state", "task": None, "queue": []})
            if generation == task_turn and not (media and worker.outcome == "completed"):
                await _respond(result, origin)

        def _step(text: str) -> None:
            current = loop
            if current and current.is_running():
                reply = _reply(source, text, brain, "executing")
                asyncio.run_coroutine_threadsafe(_broadcast(reply), current)

        def _done(text: str) -> None:
            current = loop
            if current and current.is_running():
                asyncio.run_coroutine_threadsafe(_finish(text), current)

        if execute_reflexes and (
            vision or any(s.kind in ("fill", "invoke", "tab") for s in plan(goal))
        ):
            if state["privacy"]:
                return _reply(source, "Screen access is private.", brain, "error")
            hidden_window = await asyncio.to_thread(minimize_hud)
            if state["privacy"] or task_turn != generation:
                restore_skydive(hidden_window)
                return _reply(source, "Automation cancelled.", brain, "stopped")
            if vision and not capsule.visible:
                capsule.show()
        if vision:
            await _capture(True)
        else:
            capsule.post({"type": "planning"})
        started = worker.start(
            extract_control_goal(goal) if vision else goal,
            execute=execute_reflexes,
            on_step=_step,
            on_done=_done,
        )
        if not started:
            restore_skydive(hidden_window)
            if vision:
                await _capture(False)
            return _reply(source, "Agent busy.", brain, "error")
        state["task"] = {"agent": source, "goal": goal}
        await _event({"type": "state", "task": state["task"], "queue": state["queue"]})
        return _reply(source, "On it.", brain, "executing")

    async def _dispatch_command(
        text: str,
        brain: BrainTarget,
        source: NodeSource,
    ) -> dict[str, Any]:
        request = normalize_request(text)
        if is_voice_abort(request):
            _stop()
            await _event({"type": "state", "queue": []})
            return _reply("reflex", "Stop requested.", "local-reflex", "stopped")

        if SECRET.search(request) or PRIVATE.search(request):
            return _reply("desktop", "Enter protected information yourself.", "local", "error")
        if re.fullmatch(
            r"(?:show |check )?(?:system status|system resources|ram usage)[.!?]*", request, re.I
        ):
            return _reply("local", describe_resources(await _local_stats()), "local", "completed")
        if youtube_request(request):
            return await _start_task(request, source)
        steps = plan(request)
        if state["privacy"] and uses_screen(steps):
            return _reply("desktop", "Screen access is private.", "local", "error")
        if is_desktop_control_trigger(request) or is_screen_vision_trigger(request):
            if state["privacy"]:
                return _reply("vision", "Screen access is private.", "local", "error")
            if is_desktop_control_trigger(request):
                if not execute_reflexes:
                    return _reply(
                        "vision", "Preview: screen control disabled.", "local", "completed"
                    )
                if not settings.tycho_hands_free:
                    turn = generation
                    allowed = (live or capsule.visible) and await review.request(
                        "control_mouse_and_keyboard", {"goal": extract_control_goal(request)}
                    )
                    if not allowed or turn != generation or state["privacy"]:
                        return _reply("vision", "Automation cancelled.", "local", "stopped")
                return await _start_task(request, source)
            if not execute_reflexes:
                return _reply("vision", "Preview: screen analysis disabled.", "local", "completed")
            turn = generation
            if not (live or capsule.visible) or (
                not settings.tycho_hands_free
                and not await review.request("read_screen_once", {"goal": text})
            ):
                return _reply("vision", "Screen reading cancelled.", "local", "stopped")
            async with screen_lock:
                hidden_window = await asyncio.to_thread(minimize_hud)
                if state["privacy"] or turn != generation:
                    restore_skydive(hidden_window)
                    return _reply("vision", "Cancelled.", "local", "stopped")
                if not capsule.visible:
                    capsule.show()
                await _capture(True)
                try:
                    result = ""
                    if "read" in request.lower():
                        result = await asyncio.to_thread(
                            read_screen, lambda: generation != turn or state["privacy"]
                        )
                    if not result and turn == generation and not state["privacy"]:
                        result = await analyze_screen(screen_settings, prompt=text)
                    if SECRET.search(result):
                        result = "Protected content withheld."
                finally:
                    await _capture(False)
                    restore_skydive(hidden_window)
            status = (
                "error"
                if result.startswith(("Screen vision failed", "I captured the"))
                else "completed"
            )
            return _reply("vision", result, "gemma4-vision", status)

        if is_agent_task(request):
            return await _start_task(request, source)

        reflex = handle_reflex(request, kill_switch, execute=execute_reflexes)
        if reflex.handled:
            return _reply("reflex", reflex.response, "local-reflex", "completed")

        if re.match(r"^(?:play|watch)\b", request, re.I):
            return _reply(
                "desktop",
                "What should I play? Include a title and say YouTube or Spotify.",
                "local",
                "error",
            )

        reply = await bridge_client.send_command(
            user_id=default_user_id, text=text, brain=brain, source=source
        )
        used = reply.get("brain_used", "auto")
        if used == "offline" and brain in (BrainTarget.AUTO, BrainTarget.OLLAMA):
            event = AgentEvent(
                user_id=default_user_id,
                text=text,
                source=source,
                brain=BrainTarget.OLLAMA,
                event_type=EventType.USER_MESSAGE,
            )
            answer = await local_router.generate(event, history=[])
            if answer.brain_used == BrainTarget.OLLAMA:
                return _reply("local", answer.text, "ollama", "completed")
            return _reply(
                "local",
                "Core did not respond and local Ollama could not answer. "
                "Check Ollama and the configured model. Built-in commands still work.",
                "offline",
                "error",
            )
        status = "error" if used in {"offline", "auto"} else "completed"
        return _reply("core", reply.get("text", ""), used, status)

    async def _command(text: str, brain: BrainTarget, source: NodeSource, emit: Emit) -> None:
        if is_session_end(text):
            if capsule.visible or skydive_clients:
                await _end_session()
            else:
                await emit(_reply("reflex", "Skydive is already closed.", "local", "stopped"))
            return
        start = time.perf_counter()
        turn = generation
        capsule.post({"type": "understanding"})
        try:
            out = await _dispatch_command(text, brain, source)
        except Exception:
            logger.exception("Command failed")
            out = _reply("desktop", "Could not complete the command.", "local", "error")
        if generation != turn and out["status"] != "stopped":
            return
        out["latency_ms"] = round((time.perf_counter() - start) * 1000)
        await emit(out)
        await _respond(out, source)

    async def _handle_wake(inline_command: str) -> None:
        turn = generation
        handed_off = False
        try:
            if state["privacy"]:
                return
            if is_voice_abort(inline_command) or is_session_end(inline_command):
                await _command(
                    inline_command, BrainTarget.AUTO, NodeSource.DESKTOP_VOICE, _broadcast
                )
                return
            state["greeting"] = None if inline_command else next(greetings)
            if popup_on_wake:
                await asyncio.to_thread(show_hud, wake=True)
            await _event({"type": "wake", "greeting": state["greeting"]})
            if not inline_command:
                await _speak({"source": "greeting", "text": state["greeting"]})
            elif popup_on_wake and not live:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(clients.wait(), timeout=2.5)
            if state["privacy"] or turn != generation:
                return
            await _chime()
            if state["privacy"] or turn != generation:
                return
            handed_off = True
            await _voice_turn(inline_command, BrainTarget.AUTO, _broadcast)
        except Exception:
            logger.exception("Wake command failed")
        finally:
            state["greeting"] = None
            if not handed_off and not inline_command:
                wake_daemon.resume()

    async def _voice_turn(
        text: str,
        brain: BrainTarget,
        emit: Emit,
        *,
        manual: bool = False,
        follow_up: bool = False,
        expected: int | None = None,
    ) -> None:
        turn = generation
        if expected is not None and (expected != turn or state["task"] or state["privacy"]):
            return
        repeated_wake = False
        if not text:
            # The wake handler already owns the microphone after its greeting.
            if (manual or follow_up) and not wake_daemon.try_pause():
                return
            try:
                cancel_follow_up.clear()
                stt.interrupt.clear()
                state["listening"] = True
                state["greeting"] = None
                state["follow_up"] = follow_up
                await emit({"type": "listening", "active": True, "follow_up": follow_up})
                if manual:
                    await _chime()
                    if turn != generation:
                        return
                if follow_up:
                    pcm = await asyncio.to_thread(
                        stt.record_command_until_silence,
                        start_timeout=follow_up_seconds,
                        silence_seconds=0.55,
                        cancel=cancel_follow_up,
                    )
                    if not pcm:
                        if turn == generation:
                            await _event({"type": "ready"})
                        return
                else:
                    pcm = await asyncio.to_thread(stt.record_command_until_silence)
                if turn != generation:
                    return
                await _event({"type": "transcribing"})
                transcript = await asyncio.to_thread(stt.transcribe, pcm)
                text = strip_wake_phrase(transcript)
                repeated_wake = follow_up and not text and is_wake_phrase(transcript)
            finally:
                stt.interrupt.clear()
                state["listening"] = False
                state["follow_up"] = False
                wake_daemon.resume()
                await emit({"type": "listening", "active": False})

        if turn != generation or state["privacy"]:
            return
        if repeated_wake and wake_daemon.try_pause():
            await _handle_wake("")
            return
        if follow_up and re.sub(r"[^\w\s]", "", text.casefold()).strip() in {
            "",
            "thanks",
            "thank you",
            "no thanks",
            "thats all",
            "stop listening",
            "goodbye",
        }:
            await _event({"type": "ready"})
            return
        if not text:
            await emit(
                {
                    "type": "reply",
                    "source": "voice",
                    "status": "error",
                    "text": "No speech detected.",
                    "brain_used": "local-stt",
                    "latency_ms": 0,
                }
            )
            return

        if re.fullmatch(r"open notepad and write(?: down)? what i dictate[.!?]?", text, re.I):
            await _speak({"source": "local", "text": "Dictate now."})
            if turn != generation or state["privacy"] or not wake_daemon.try_pause():
                return
            state["listening"] = True
            try:
                stt.interrupt.clear()
                await emit({"type": "listening", "active": True})
                pcm = await asyncio.to_thread(stt.record_command_until_silence)
                text = await asyncio.to_thread(stt.transcribe, pcm) if pcm else ""
            finally:
                state["listening"] = False
                stt.interrupt.clear()
                wake_daemon.resume()
                await emit({"type": "listening", "active": False})
            if not text or turn != generation or state["privacy"] or is_voice_abort(text):
                await emit(_reply("agent", "Dictation cancelled.", "local", "stopped"))
                return
            text = "dictate " + text
        await emit(
            {"type": "transcript", "text": "Protected input" if SECRET.search(text) else text}
        )
        await _command(text, brain, NodeSource.DESKTOP_VOICE, emit)

    async def _collect_telemetry() -> dict[str, Any]:
        asus_stats, lenovo_stats = await asyncio.gather(
            asyncio.to_thread(get_local_telemetry),
            bridge_client.fetch_core_status(),
        )
        monitor.observe(asus_stats)
        return {
            "type": "telemetry",
            "asus": asus_stats,
            "lenovo": lenovo_stats,
            "gaze": gaze_tracker.get_gaze(),
        }

    @app.get("/", response_class=HTMLResponse)
    async def hud_index() -> HTMLResponse:
        if _HUD_HTML_PATH.exists():
            return HTMLResponse(_HUD_HTML_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>Tycho HUD missing index.html</h1>", status_code=500)

    @app.get("/api/state")
    async def get_state() -> dict[str, Any]:
        return {
            **state,
            "wake_running": voice_wake and wake_daemon.is_running,
            "hotkey": wake_daemon.hotkey_registered,
            "bindings": shortcuts.keys,
            "registered": shortcuts.registered,
            "mic_active": stt.microphone_ready.is_set() and not state["privacy"],
            "microphone_ready": stt.microphone_ready.is_set() and not state["privacy"],
            "whisper_loaded": stt.is_model_loaded,
            "aborted": kill_switch.is_triggered(),
        }

    @app.get("/skydive", response_class=HTMLResponse)
    async def skydive() -> HTMLResponse:
        return HTMLResponse(
            _HUD_HTML_PATH.with_name("skydive.html").read_text(encoding="utf-8"),
            headers={
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'",
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
            },
        )

    @app.get("/api/memory/search")
    async def api_memory_search(q: str = "", limit: int = 12) -> dict[str, Any]:
        return await bridge_client.search_memory(q, limit=limit)

    @app.get("/api/processes")
    async def get_processes(sort_by: str = "ram", limit: int = 24) -> dict[str, Any]:
        procs = await asyncio.to_thread(get_top_processes, limit, sort_by)
        return {"type": "processes", "processes": procs}

    @app.get("/api/telemetry")
    async def get_telemetry() -> dict[str, Any]:
        return await _collect_telemetry()

    @app.websocket("/ws")
    async def hud_ws(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        host = websocket.headers.get("host")
        if origin and origin not in {f"http://{host}", f"https://{host}"}:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        await websocket.send_json(
            {
                "type": "state",
                **state,
                "pending": review.pending,
                "hotkey": wake_daemon.hotkey_registered,
                "bindings": shortcuts.keys,
                "registered": shortcuts.registered,
                "mic_active": stt.microphone_ready.is_set() and not state["privacy"],
            }
        )
        active_sockets.add(websocket)
        if websocket.query_params.get("live") == "1":
            live.add(websocket)
            if websocket.query_params.get("surface") == "skydive":
                skydive_clients.add(websocket)
            disconnected.clear()
            clients.set()
            if samples:
                await websocket.send_json(samples)

        async def send(payload: Payload) -> None:
            if websocket in active_sockets:
                with contextlib.suppress(WebSocketDisconnect, RuntimeError, OSError):
                    await websocket.send_json(payload)

        async def search(query: str, limit: int) -> None:
            result = await bridge_client.search_memory(query, limit=limit)
            await send({"type": "memory_results", **result})

        async def processes(sort: str) -> None:
            try:
                rows = await asyncio.to_thread(get_top_processes, 24, sort)
                await send({"type": "processes", "processes": rows})
            except Exception:
                logger.exception("Process scan failed")
                await send({"type": "processes", "processes": [], "error": "Scan unavailable"})

        async def handle(msg: Payload) -> None:
            kind = msg.get("type", "command")
            if kind == "exit" and shutdown and msg.get("confirmed") is True:
                _stop()
                wake_daemon.stop()
                await _broadcast({"type": "exiting"})
                shutdown()
            elif kind == "exit_fullscreen" and popup_on_wake:
                await asyncio.to_thread(exit_hud_fullscreen)
            elif kind == "set_mode":
                mode = msg.get("mode")
                if mode not in ("full", "core", "stream", "focus"):
                    await send({"type": "error", "text": "Unknown workspace."})
                    return
                if not msg.get("initial") or not state["mode"]:
                    state["mode"] = mode
                await _broadcast({"type": "state", "mode": state["mode"]})
            elif kind == "abort":
                _stop()
                await _broadcast(_reply("reflex", "Stop requested.", "local-reflex", "stopped"))
                await _event({"type": "state", "queue": []})
            elif kind == "decision":
                review.resolve(str(msg.get("id")), msg.get("allow") is True)
            elif kind == "privacy":
                private = msg.get("enabled") is True
                state["privacy"] = private
                if private:
                    _stop()
                    capsule.post({"type": "clear"})
                    wake_daemon.private.set()
                    stt.muted.set()
                    state["camera_enabled"] = False
                    await asyncio.to_thread(gaze_tracker.stop)
                else:
                    stt.muted.clear()
                    wake_daemon.private.clear()
                await _broadcast({"type": "state", **state})
            elif state["privacy"] and kind in ("listen_once", "screen_vision", "toggle_camera"):
                await send({"type": "error", "text": "Sensor access is private."})
            elif kind == "shortcuts":
                try:
                    keys = validate(str(msg.get("command", "")), str(msg.get("desktop", "")))
                    PREFS.parent.mkdir(exist_ok=True, parents=True)
                    PREFS.write_text(
                        json.dumps(dict(zip(("command", "desktop"), keys, strict=True))),
                        encoding="utf8",
                    )
                    await send(
                        {"type": "shortcuts", "message": "Saved. Exit Tycho and restart to apply."}
                    )
                except (ValueError, OSError) as exc:
                    await send({"type": "shortcuts", "message": str(exc)})
            elif kind == "toggle_camera":
                if state["camera_enabled"]:
                    state["camera_enabled"] = False
                    await asyncio.to_thread(gaze_tracker.stop)
                else:
                    state["camera_enabled"] = gaze_tracker.start()
                await _broadcast({"type": "state", "camera_enabled": state["camera_enabled"]})
            elif kind == "toggle_voice":
                state["voice_enabled"] = not state["voice_enabled"]
                if not state["voice_enabled"]:
                    tts.interrupt()
                await _broadcast({"type": "state", "voice_enabled": state["voice_enabled"]})
            elif kind == "search_memory":
                _spawn(
                    search(str(msg.get("query", "")), max(1, min(int(msg.get("limit", 12)), 50)))
                )
            elif kind in ("request_processes", "terminate_process"):
                if kind == "terminate_process":
                    pid = int(msg.get("pid", 0))
                    if execute_reflexes:
                        if not await review.request("terminate_process", {"pid": pid}):
                            return
                        result = await asyncio.to_thread(terminate_user_process, pid)
                    else:
                        result = {"ok": False, "message": "Process control disabled in dry run."}
                    await send({"type": "process_result", **result})
                _spawn(processes(str(msg.get("sort_by", "ram"))))
            elif kind == "request_telemetry":
                await send(await _collect_telemetry())
            elif kind in ("command", "listen_once", "screen_vision"):
                raw = str(msg.get("brain", "auto")).lower()
                brain = (
                    BrainTarget(raw) if raw in {b.value for b in BrainTarget} else BrainTarget.AUTO
                )
                text = str(msg.get("text", "")).strip()
                if kind == "listen_once":
                    _spawn(_voice_turn("", brain, send, manual=True))
                elif kind == "screen_vision":
                    _spawn(_command("Analyze my screen", brain, NodeSource.DESKTOP_HUD, send))
                elif text:
                    _spawn(_command(text, brain, NodeSource.DESKTOP_HUD, send))
            else:
                await send({"type": "error", "text": "Unknown request."})

        try:
            while True:
                try:
                    message = await websocket.receive_json()
                    if not isinstance(message, dict):
                        raise ValueError
                    await handle(message)
                except (ValueError, TypeError, OverflowError):
                    await send({"type": "error", "text": "Invalid request."})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            active_sockets.discard(websocket)
            live.discard(websocket)
            skydive_clients.discard(websocket)
            if not live and not capsule.visible:
                review.cancel()
                clients.clear()
                disconnected.set()
                samples.clear()

    return app

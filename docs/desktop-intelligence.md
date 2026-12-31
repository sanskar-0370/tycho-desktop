# Tycho desktop intelligence

**Engineering roadmap and Phase 1–2 implementation notes · Windows 11**

Use the ASUS laptop for interactive work. Keep the Ubuntu Lenovo service optional. The user can type a command, stop an action and check system status without reaching a model or the private network. The laptop controls its own desktop. An offline Core must never turn an ambiguous request into shell execution.

## Architecture and ownership

The diagram shows the target structure. The bridge now shares a local task coordinator across both interfaces. Provider routing and long-term context remain later phases.

```text
Draconis HUD  ·  Skydive  ·  Ctrl+Space  ·  microphone
                          │
                 Local FastAPI bridge
             Session, origin, privacy, stop
                          │
                 Task coordinator ─────── progress → clients
             plan · authorize · run · verify
              │           │               │
        Tool workers   Model router    Context broker
        Windows UIA    Local Ollama    Local preferences
        Playwright     Optional Core   Optional FTS5 history
        File tools     Opt-in cloud    One-shot screen access
              │
     Resource monitor → local status and alerts
```

| Boundary | Responsibility | Safety and failure behavior |
| --- | --- | --- |
| Desktop bridge and clients | Accept voice and text once, emit state and results to all subscribed clients. Keep the capsule separate from microphone lifetime. | Loopback only. Preserve origin checks. Closing Skydive ends the session. Esc cancels work. |
| Audio | Own microphone arbitration, endpoint detection, recognition, synthesis and playback. | Do not persist raw audio. Mute during playback. Drop interrupted recordings. Never run an action from a partial transcript. |
| Coordinator and tools | Extract the existing queue from the bridge. Route supported commands to DesktopAgent. Delegate UI, browser, media, files and vision to bounded workers. | One foreground action at a time. Explicitly confirm destructive effects and untrusted actions. Stop on ambiguous targets. Never retry an uncertain write or click. |
| Model router | Separate model selection from tool authorization. Treat model output as a proposal. | Keep the local Gemma model at 2,048 context tokens with thinking disabled. No unapproved cloud fallback. Distinguish provider failure from tool failure. |
| Context and memory | Separate session state, opt-in durable preferences, Core history and temporary screen observations. | Scope by identity and purpose. Never store authentication data, screenshots or transcripts as preferences. |
| Resource monitor | Sample aggregate counters for the visible HUD or an explicit request. Reuse the existing process explorer. | No new background polling service. Network counters measure volume only. Keep process details local. |

## Roadmap and acceptance criteria

Each phase has an independent release gate. Numeric targets below are initial engineering budgets, pending agreement on target hardware and workloads. Passing a simulated test does not establish real-world speech accuracy or device latency.

### 1 · Baseline, resource lifetime and local diagnostics — implemented in this change

| Item | Engineering change and tradeoff | Acceptance |
| --- | --- | --- |
| RAM | Load Playwright on first use. Disable Kokoro arena and pattern reuse to reduce retained temporary allocations. Release its engine after 120 seconds of inactivity, checked every 30 seconds. Preserve only fixed greetings. A later reply may incur a cold start. | Fresh Python imports under 100 MiB on the reference laptop. Eight-second fixture below 1,300 KiB of traced allocations. Test that release clears model references and preserves fixed cues. |
| Voice | Consume 50 ms frames with at most 300 ms of pre-roll. Use 500 ms silence for wake and 550 ms for commands. Keep Whisper final-pass recognition and existing segmented neural playback. Shorter silence can split a hesitant phrase. | Preserve a 400 ms mid-command pause in replay. Reject canceled or muted buffers. Confirm inline and two-part requests still route locally. Validate with real speakers before lowering the threshold again. |
| On-demand profile | Optional `TYCHO_VOICE_ON_DEMAND=true` in the local environment. Restart Tycho to apply. Shortcuts stay active. No passive wake detection or STT/TTS prewarming. Whisper unloads after 120 seconds of idle time. | No microphone capture or warmed speech models on startup. Ctrl+Space still works. Leave the setting false to keep voice wake. |
| HUD and monitoring | Show process RSS, disk use and network rates in Node details. Show RAM and disk warnings at 90%, reset below 85%. Reuse subscribed telemetry. Ask “System status” without a model. | No fabricated first rate or rates from reset counters. Trigger one warning per threshold crossing. Test five screen sizes, reduced motion, eleven states and offline status. |
| Regression coverage | Benchmark a fresh interpreter. Exercise the real speech models only when explicitly requested. Keep CI independent of audio devices, model downloads and GitHub login. | Windows Ruff, strict MyPy and pytest pass. Check Linux Python 3.11 typing, including the explicit non-Windows return from the launcher. Run hosted CI before merge. |

### 2 · Permissions, orchestration and background work — implementation and release gates

| Item | Approach and tradeoff | Release gate |
| --- | --- | --- |
| Tool calling | Introduce a typed registry with argument schema, side-effect class, deadline, cancellation hook and result verifier. Use current Windows UIA, Playwright and file adapters. Resolve and check targets again at execution. | Exercise each adapter in preview and live test fixtures. Zero shell calls for recognized GUI tasks. Zero destructive actions after rejection, expiration, focus loss or a changed target. |
| Approval policy | Centralize risk checks in a single executor. Bind approval to the job, target and arguments. Require explicit review for delete, overwrite, process termination, external submissions, installation and shell scripts even in hands-free mode. | Every high-risk fixture produces one scoped review. Reusing a token or changing arguments fails. A screen label or model output cannot grant authorization. |
| Job state and delegation | Replace queue tuples with job IDs, parent IDs, timestamps and state transitions. Keep one desktop owner. Allow two concurrent read-only workers. Start with the existing four waiting slots and eight-step limit. | Concurrent HUD and Skydive commands produce one execution per job. Progress survives client reconnect. No new foreground step starts after cancellation. A blocked provider cannot stall the UI. |
| Scheduling and recovery | Add opt-in local schedules with time zone and missed-run policies. Persist minimal job metadata with SQLite. Retry a timed-out read once. Mark interrupted side effects as needing review. | Test sleep/resume, restart, clock changes and duplicate submissions. Zero replayed clicks, sends or file writes after a restart. Emit a cancellation acknowledgement within 250 ms at p95, measured separately from OS completion. |

#### What runs today

- `desktop/jobs.py` tracks one desktop owner, four waiting commands, four background checks and up to two concurrent diagnostic reads. Each worker attempt references a parent job. `bridge.py` publishes progress on the existing socket, provides `GET /api/jobs` and handles `cancel_job` with the job ID. The bridge rejects repeated client request IDs within its last 128 submissions. Repeating a spoken command creates a fresh request.
- `control/tools.py` validates the six model tools and classifies parsed actions. Reviews expire after 90 seconds. The browser pins the reviewed element and checks the URL and element again. Process control rechecks the name and creation time. File reviews compare local identity and modification time. These checks narrow the opportunity for a target to change. They cannot make an external application transactional.
- A five-minute foreground watchdog requests a cooperative stop. A synchronous call keeps the desktop until it returns. Tool time budgets reject late results. Only timed-out reads get a second attempt. Each background sample has a five-second budget. Cancel acknowledges the request separately from OS completion.
- A one-shot diagnostic stores a UTC deadline and displays local time. The scheduler rechecks the wall clock at most five seconds apart while a check is pending. A late start has a 60-second grace period. A missing or corrupt job store disables durable scheduling. In preview mode a schedule only returns a description.
- The local SQLite journal retains 32 terminal records plus outstanding jobs. It stores ID, kind, state and timestamps. No prompt, tool arguments, approval token, screenshot or diagnostic reading goes into that table. On startup, interrupted foreground actions become `review_required`, queued commands stop and only pending diagnostic timers resume.

Run `pytest -q -s tests/test_jobs.py` for recovery, duplicate submission, scoped review, changed targets and the 40-sample cancellation benchmark. A Windows 11 run measured 4.11 ms at p95 through the in-process WebSocket client with real SQLite writes. This excludes network, speech and OS completion. Restart and missed deadlines use fixtures. Run `python scripts/check_live.py` on an interactive desktop to exercise a disposable browser form, a Windows button and cross-window scheduling and cancellation.

### 3 · Provider selection, memory and low-latency speech — depends on Phase 2

| Item | Approach and tradeoff | Release gate |
| --- | --- | --- |
| Routing | Route status and known commands locally. In Auto mode rank allowed providers using task type, recent latency, model availability and remaining deadline. Probe failed services with backoff. Keep explicit local requests on the device. | Test local-only, Core offline, unavailable Ollama, missing model, cloud denied and cloud permitted. Zero external calls for private requests. A failed probe must not add a new timeout to every subsequent turn. |
| Persistent memory | Add opt-in local SQLite preferences with provenance, expiry and view/edit/forget controls. Use a Windows user-scoped store with OS-backed protection for sensitive fields. Keep existing Core FTS5 history independently controllable. | A saved preference survives restart. Forgotten or expired items disappear from retrieval. Privacy mode suppresses new captures and writes. Deleting local preferences must never imply server deletion. Test identity isolation. |
| Voice pipeline | Trial overlapping STT windows for longer phrases. Restrict interim results to UI feedback. Start local synthesis on a stable sentence, buffer at most one next segment and discard stale chunks on interruption. Benchmark against the existing final-pass path before enabling it. | On a consented 50-utterance suite compare false wakes, command accuracy, first audible reply and full completion. Target at least 20% lower warm p95 with no additional incorrect actions. Track cold-start latency independently. |

### 4 · Screen understanding, ergonomics and deployment — depends on Phases 2 and 3

| Item | Approach and tradeoff | Release gate |
| --- | --- | --- |
| Screen context | Prefer UIA names and roles. On explicit request capture only a selected window or crop. Apply local OCR before a resized local vision request. Drop frames after the turn. Require fresh permission for a changed window. | Zero frames before opt-in or during privacy mode. One outstanding frame at most. No credentials in model payloads or logs. Use test windows to verify changed focus aborts input. |
| HUD and operations | Show job progress, cancel, the actual provider and offline reasons. Coalesce stale updates. Retain keyboard navigation, reduced motion and hidden-window suspension. Avoid adding a second rendering engine. | No clipped controls at the five existing viewport sizes. Test repeated connection loss. Compare browser-process memory and frame timing separately from Python RSS. |
| Release | Run a Windows session with real microphone input and a separate Ubuntu Core soak. Verify reconnect, Telegram review and the 08:00 IST digest. Keep public and private Git histories independent. | Both Linux workflows green. Eight-hour soak with no missed scheduled run, stuck microphone or duplicate action. After warm-up require less than 10% sustained memory growth under a repeated workload. |

## How to measure

Run from the project directory in a fresh PowerShell session.

```powershell
.\.venv\Scripts\Activate.ps1
ruff check src tests
mypy --strict src tests
pytest -v
mypy --strict --platform linux --python-version 3.11 src tests
python scripts/benchmark_desktop.py --max-capture-kib 1300 --max-endpoint-ms 550
python scripts/benchmark_desktop.py --models --runs 10 --max-peak-mib 875 --max-response-ms 4600
python scripts/check_hud.py
```

The first benchmark uses generated float32 samples and counts captured frames. The second requires cached small.en Whisper and local Kokoro files. It synthesizes “Open GitHub,” resamples the audio, runs speech recognition, checks a local action preview, and renders the expected confirmation to a muted sink. It does not open GitHub, record the microphone, use a cloud model or play sound. Each threshold is optional and a failed budget exits nonzero.

The response estimate adds the measured silence window to the elapsed time from captured PCM through transcription, preview routing and confirmation synthesis. It excludes wake processing, the chime, actual app launch, network delays and audio hardware. The eight-second capture fixture measures traced Python allocations. Process RSS includes native allocations but excludes Chromium, Ollama and server processes. Releasing a model reference does not guarantee immediate RSS reclamation.

### Reference measurements

Windows 11, Python 3.14, ten warm replays per version. The baseline uses the code before this change and the same fixed replay. Ten samples are a smoke test. For ten samples the nearest-rank p95 is the slowest observation.

| Measurement | Baseline | First optimized run |
| --- | ---: | ---: |
| Desktop import RSS | 82.5 MiB | 74.4 MiB |
| Warm RSS after model setup | 624.4 MiB | 586.6 MiB |
| Benchmark process peak | 874.8 MiB | 786.5 MiB |
| Capture peak allocations | 1,693.9 KiB | 1,091.7 KiB |
| Command silence window | 900 ms | 550 ms |
| Median recognition | 2,222 ms | 1,806 ms |
| Estimated median response | 4,051 ms | 3,913 ms |
| Estimated p95 response | 4,573 ms | 4,106 ms |

A second optimized run passed the four budgets above. Peak RSS was 787.1 MiB, median response 3,747 ms and p95 3,891 ms. After explicitly releasing Kokoro the test process used 543.4 MiB. After also releasing Whisper it used 242.4 MiB. These last two readings demonstrate cleanup in the replay process. A running hands-free session intentionally keeps Whisper loaded.

Do not claim a 500 MB full voice footprint or a 300 ms speech response. The silence window alone exceeds 300 ms. Treat those example goals separately from an immediate visual acknowledgement. Repeat under comparable power, thermal and background-load conditions before attributing a change in inference speed to an optimization.

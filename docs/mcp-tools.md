# Run Tycho Core

Core handles Telegram, per-user conversation history, health checks and a daily digest. The Windows desktop runs independently. Start with [the private bot setup](../README.md#set-up-telegram).

## One computer

Run `python -m tycho.server.main` in an environment with `.[server]` installed. The default listener is `127.0.0.1:8765`. Core and the desktop can use the same local Ollama installation. Only Core needs a Telegram token.

## Docker Compose

The supplied Compose file builds the server from source. Use a current Docker Engine with Compose v2 or Docker Desktop. Keep a dedicated `.env` on the server and never add that file to the build context. Stop any other poller using this token before starting the container.

1. Copy `.env.example` to `.env` if needed. Set your token, allowed user ID and model endpoint. Inside a container, `127.0.0.1` refers to the container. On Docker Desktop, use `OLLAMA_BASE_URL=http://host.docker.internal:11434` if Ollama is reachable there. On Linux use a private model service reachable by the container or run Core directly on the host alongside Ollama.
2. Create `data/` on the host. Compose mounts that directory at `/app/data` for SQLite. The non-root `tycho` container user needs write access. On Linux, check the image user with `docker compose run --rm --no-deps tycho-core id` after building. Grant access only to the intended account. Back up existing databases before changing storage.
3. From the project root, run the following commands.

```sh
docker compose build tycho-core
docker compose up -d tycho-core
docker compose ps
curl --fail http://127.0.0.1:8765/health
```

A healthy response contains `"status":"ok"`. If this is the first launch, use `/whoami` in a private chat and set the allowlist as described in the README. Recreate the container after changing `.env` with `docker compose up -d --force-recreate tycho-core`. Use `docker compose down` to stop it. The host data directory persists.

The container listens internally on port 8765. Compose [publishes it to loopback](https://docs.docker.com/engine/network/port-publishing/) and leaves the host Docker socket unmounted. Container metrics can differ from host metrics. Docker inventory is unavailable without a working Docker CLI and permission to access the daemon. The assistant does not need the host socket to answer questions.

## Connect a second computer

Keep the desktop and server configuration files separate. Put the same numeric ID in `TELEGRAM_ALLOWED_USER_IDS` on both machines. Leave the bot token and any Gemini key blank on the desktop. On a trusted network with SSH already set up, start this tunnel from the desktop after replacing the example login.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8765:127.0.0.1:8765 user@server
```

Verify the SSH host identity and leave the tunnel running. Keep `TYCHO_CORE_URL=http://127.0.0.1:8765` on the desktop. Open `http://127.0.0.1:8765/health` there to test the tunnel. Ollama for general Core chat must be reachable **from Core**. Desktop-only tools use the desktop's model endpoint.

## Interfaces and boundaries

| Interface | Purpose |
| --- | --- |
| `GET /health` | Core liveness. Does not check model inference. |
| `GET /telemetry` | CPU, RAM, disk and available service metrics. |
| `GET /memory/search` | SQLite FTS5 history for an allowlisted `user_id`. Optional `q` and `limit`, with a maximum of 50 results. |
| `POST /events` and native `/ws` | Queue a request with `user_id` and `text`. Browser clients should use the desktop HUD. |
| Telegram | `/whoami` returns the sender's ID in private. `/status`, chat and `/approve_test` require an allowed ID. The test exercises approval buttons without executing a command. The digest is scheduled at 08:00 IST. |

These APIs assume a trusted local client. An ID filter cannot prove the identity of a remote caller. Keep all listeners private and avoid publishing logs, memory queries, environment dumps or Docker inspection output.

The [MCP module](../src/tycho/server/mcp_server.py) defines tools for metrics, Docker status and notes. Running the Telegram gateway does not by itself publish a separate MCP service.

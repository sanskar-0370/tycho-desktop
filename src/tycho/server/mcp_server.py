from __future__ import annotations

import platform
import shutil
import subprocess
from typing import Any

from fastmcp import FastMCP

from tycho.server.memory import MemoryStore


def get_system_metrics() -> dict[str, Any]:
    disk = shutil.disk_usage(".")
    return {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "disk_total_gb": round(disk.total / (1024**3), 2),
    }


def list_docker_containers() -> list[str]:
    try:
        proc = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}: {{.Status}}"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return [f"docker unavailable: {proc.stderr.strip() or 'non-zero exit'}"]
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        return lines or ["No running Docker containers."]
    except FileNotFoundError:
        return ["docker CLI not installed on this node."]
    except subprocess.TimeoutExpired:
        return ["docker ps timed out."]


def build_mcp_server(memory: MemoryStore) -> FastMCP:
    mcp = FastMCP("tycho-core")

    @mcp.tool()
    def system_metrics() -> dict[str, Any]:
        """Return basic OS and disk free-space metrics for the host node."""
        return get_system_metrics()

    @mcp.tool()
    def docker_status() -> list[str]:
        """List running Docker containers and their current health status."""
        return list_docker_containers()

    @mcp.tool()
    def search_notes(user_id: str, query: str, limit: int = 5) -> list[dict[str, str]]:
        """Search Tycho's SQLite FTS5 memory for past notes and conversations."""
        hits = memory.search(user_id=user_id, query=query, limit=limit)
        return [
            {
                "role": h.role,
                "source": h.source,
                "content": h.content,
                "created_at": h.created_at,
            }
            for h in hits
        ]

    return mcp

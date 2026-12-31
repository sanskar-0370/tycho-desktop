from __future__ import annotations

import platform
import subprocess
import time
from typing import Any

import psutil  # type: ignore[import-untyped]

PROTECTED_PROCESSES: frozenset[str] = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "winlogon.exe",
        "dwm.exe",
        "explorer.exe",
        "fontdrvhost.exe",
        "memory compression",
    }
)


def parse_nvidia_smi_output(raw: str) -> dict[str, Any]:
    line = raw.strip().splitlines()[0] if raw.strip() else ""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 4:
        return {
            "available": False,
            "util_percent": 0,
            "vram_used_mb": 0,
            "vram_total_mb": 0,
            "temp_c": 0,
        }
    try:
        return {
            "available": True,
            "util_percent": int(float(parts[0])),
            "vram_used_mb": int(float(parts[1])),
            "vram_total_mb": int(float(parts[2])),
            "temp_c": int(float(parts[3])),
            "name": parts[4] if len(parts) > 4 else None,
        }
    except ValueError:
        return {
            "available": False,
            "util_percent": 0,
            "vram_used_mb": 0,
            "vram_total_mb": 0,
            "temp_c": 0,
        }


def get_gpu_telemetry() -> dict[str, Any]:
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if proc.returncode != 0:
            return parse_nvidia_smi_output("")
        return parse_nvidia_smi_output(proc.stdout)
    except (OSError, subprocess.TimeoutExpired):
        return parse_nvidia_smi_output("")


def get_local_telemetry(*, include_gpu: bool = True) -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(".")
    try:
        net = psutil.net_io_counters()
    except (psutil.Error, OSError):
        net = None
    return {
        "device": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "cores": psutil.cpu_count(),
        "cpu_percent": round(float(psutil.cpu_percent(interval=0.12)), 1),
        "ram_percent": round(float(vm.percent), 1),
        "ram_used_gb": round(float(vm.used) / (1024**3), 1),
        "ram_total_gb": round(float(vm.total) / (1024**3), 1),
        "disk_percent": round(float(disk.percent), 1),
        "tycho_mib": round(psutil.Process().memory_info().rss / 2**20, 1),
        "_network": (net.bytes_recv, net.bytes_sent) if net else None,
        "_sample_time": time.monotonic(),
        **({"gpu": get_gpu_telemetry()} if include_gpu else {}),
    }


class ResourceMonitor:
    """Constant-space rate and threshold tracking, owned by one bridge event loop."""

    def __init__(self) -> None:
        self._previous: tuple[float, int, int] | None = None
        self._high: set[str] = set()

    def update(self, data: dict[str, Any], counters: tuple[int, int] | None, now: float) -> None:
        previous = self._previous
        if counters is None:
            self._previous = None
        elif previous is None or now - previous[0] >= 0.5:
            self._previous = (now, *counters)
            if previous and now - previous[0] <= 15:
                elapsed = now - previous[0]
                for key, value, old in zip(
                    ("rx_kib_s", "tx_kib_s"), counters, previous[1:], strict=True
                ):
                    if value >= old:
                        data[key] = round((value - old) / 1024 / elapsed, 1)
        for key in ("ram", "disk"):
            percent = data.get(key + "_percent")
            if percent is None:
                continue
            if percent >= 90:
                self._high.add(key)
            elif percent < 85:
                self._high.discard(key)
        data["pressure"] = sorted(self._high)

    def observe(self, data: dict[str, Any]) -> None:
        self.update(data, data.pop("_network", None), data.pop("_sample_time", time.monotonic()))


def describe_resources(data: dict[str, Any]) -> str:
    message = (
        f"CPU {data['cpu_percent']}%, RAM {data['ram_percent']}%, "
        f"disk {data['disk_percent']}%. Tycho uses {data['tycho_mib']} MiB."
    )
    if "rx_kib_s" in data and "tx_kib_s" in data:
        message += f" Network {data['rx_kib_s']} KiB/s down, {data['tx_kib_s']} KiB/s up."
    return message


def get_top_processes(limit: int = 24, sort_by: str = "ram") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            info = proc.info
            pid = int(info.get("pid") or 0)
            name = str(info.get("name") or "unknown")
            if pid <= 4:
                continue
            mem_info = info.get("memory_info")
            ram_mb = round(float(mem_info.rss) / (1024**2), 1) if mem_info else 0.0
            cpu_pct = round(float(info.get("cpu_percent") or 0.0), 1)
            rows.append(
                {
                    "pid": pid,
                    "name": name,
                    "cpu_percent": cpu_pct,
                    "ram_mb": ram_mb,
                    "protected": name.lower() in PROTECTED_PROCESSES,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    key = "cpu_percent" if sort_by == "cpu" else "ram_mb"
    rows.sort(key=lambda r: float(r[key]), reverse=True)
    # Windows checks suspended threads to get status. Only do that for visible rows.
    visible = rows[:limit]
    for row in visible:
        try:
            row["status"] = psutil.Process(row["pid"]).status()
        except psutil.Error:
            row["status"] = "unknown"
    return visible


def process_identity(pid: int) -> tuple[str, float] | None:
    try:
        proc = psutil.Process(pid)
        return proc.name(), float(proc.create_time())
    except (psutil.Error, ValueError, OverflowError):
        return None


def terminate_user_process(pid: int, expected: tuple[str, float] | None = None) -> dict[str, Any]:
    if pid <= 4:
        return {"ok": False, "message": f"PID {pid} is a protected kernel process."}
    try:
        proc = psutil.Process(pid)
        name = proc.name()
        if expected and (name, proc.create_time()) != expected:
            return {"ok": False, "message": "Process changed. Request a fresh review."}
        if name.lower() in PROTECTED_PROCESSES:
            return {
                "ok": False,
                "message": f"Blocked: {name} (PID {pid}) is a protected OS process.",
            }
        proc.terminate()
        return {"ok": True, "message": f"Sent graceful terminate signal to {name} (PID {pid})."}
    except psutil.NoSuchProcess:
        return {"ok": False, "message": f"Process PID {pid} no longer exists."}
    except psutil.AccessDenied:
        return {
            "ok": False,
            "message": f"Access denied terminating PID {pid} (requires elevation).",
        }

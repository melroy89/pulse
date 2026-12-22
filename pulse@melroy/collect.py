"""Produce one read-only snapshot for the Cinnamon applet."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from diagnostics import amd_gpu_name, diagnostics_sample
from inference import discover
from memory import memory_sample
from network import network_samples


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def number(value, divisor=1):
    try:
        result = float(value) / divisor
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def sensor(path, divisor=1):
    return number(read(path), divisor)


def hwmon(directory):
    return {read(path / "name"): path for path in directory.glob("hwmon*")}


def cpu_sample():
    ticks = [int(value) for value in read(Path("/proc/stat")).splitlines()[0].split()[1:9]]
    sensors = hwmon(Path("/sys/class/hwmon"))
    cpu = sensors.get("k10temp") or sensors.get("coretemp")
    socket = sensors.get("amd_hsmp_hwmon")
    return {
        "total": sum(ticks),
        "idle": ticks[3] + ticks[4],
        "temperature": sensor(cpu / "temp1_input", 1000) if cpu else None,
        "watts": sensor(socket / "power1_input", 1_000_000) if socket else None,
    }


def amd_gpus():
    for card in sorted(Path("/sys/class/drm").glob("card*")):
        device = card / "device"
        if not re.fullmatch(r"card\d+", card.name) or read(device / "vendor") != "0x1002":
            continue
        monitor = hwmon(device / "hwmon").get("amdgpu")
        hotspot = None
        if monitor:
            for label in monitor.glob("temp*_label"):
                if read(label).lower() == "junction":
                    hotspot = sensor(label.with_name(label.name.replace("_label", "_input")), 1000)
                    break
        yield {
            "id": device.resolve().name,
            "name": amd_gpu_name(device),
            "busy": sensor(device / "gpu_busy_percent"),
            "vram": sensor(device / "mem_info_vram_used", 1024**3),
            "watts": sensor(monitor / "power1_average", 1_000_000) if monitor else None,
            "hotspot": hotspot,
        }


def nvidia_gpus():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return []
    try:
        result = subprocess.run(
            [executable, "--query-gpu=index,name,utilization.gpu,memory.used,power.draw,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=0.7, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in result.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) == 6:
            index, name, busy, vram, watts, temperature = fields
            gpus.append({
                "id": f"nvidia-{index}", "name": name, "busy": number(busy),
                "vram": number(vram, 1024), "watts": number(watts),
                "temperature": number(temperature),
            })
    return gpus


def disk_samples():
    for path in sorted(Path("/sys/block").iterdir()):
        if not (path / "device").exists() or read(path / "size") == "0":
            continue
        stats = read(path / "stat").split()
        if len(stats) < 10:
            continue
        device = path / "device"
        monitor = next(iter(hwmon(device).values()), None)
        if monitor is None:
            monitor = next(iter(hwmon(device / "hwmon").values()), None)
        yield {
            "id": path.name,
            "name": read(path / "device/model") or path.name,
            "read": int(stats[2]) * 512,
            "written": int(stats[6]) * 512,
            "busy_ms": int(stats[9]),
            "temperature": sensor(monitor / "temp1_input", 1000) if monitor else None,
        }


def snapshot(port):
    with ThreadPoolExecutor(max_workers=2) as pool:
        inference = pool.submit(discover, port)
        nvidia = pool.submit(nvidia_gpus)
        timestamp = time.monotonic()
        cpu = cpu_sample()
        amd = list(amd_gpus())
        disks = list(disk_samples())
        return {
            "time": timestamp, "cpu": cpu, "gpus": amd + nvidia.result(),
            "disks": disks, "network": network_samples(), "memory": memory_sample(),
            "diagnostics": diagnostics_sample(), "inference": inference.result(),
        }


def publish_inference(servers):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        return
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=runtime, delete=False) as file:
            temporary = Path(file.name)
            json.dump({"time": time.monotonic(), "servers": servers}, file)
        temporary.replace(Path(runtime) / "pulse-inference.json")
    except OSError:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    sample = snapshot(int(sys.argv[1]))
    if "--publish" in sys.argv[2:]:
        publish_inference(sample["inference"])
    print(json.dumps(sample, allow_nan=False))

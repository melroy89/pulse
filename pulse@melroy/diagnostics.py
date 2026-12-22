"""Read optional cooling sensors and negotiated PCIe link details."""

import math
from pathlib import Path
import re


SYS_CLASS = Path("/sys/class")


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def amd_gpu_name(device):
    """Use a revision-specific libdrm ID, since AMD reuses PCI device IDs."""
    pci_id = _read(device / "device").removeprefix("0x").upper()
    revision = _read(device / "revision").removeprefix("0x").upper()
    if not pci_id or not revision:
        return "AMD Radeon"
    for path in (Path("/usr/share/libdrm/amdgpu.ids"), Path("/usr/share/hwdata/amdgpu.ids")):
        for line in _read(path).splitlines():
            fields = [field.strip() for field in line.split(",", 2)]
            if len(fields) == 3 and fields[:2] == [pci_id, revision] and fields[2]:
                return fields[2]
    return "AMD Radeon"


def _number(path):
    try:
        value = float(_read(path).split()[0])
    except (ValueError, IndexError):
        return None
    return value if math.isfinite(value) else None


def _labelled_sensors(directory, prefix):
    for label in sorted(directory.glob(f"{prefix}*_label")):
        name = _read(label)
        value = _number(label.with_name(label.name.replace("_label", "_input")))
        if name and value is not None:
            yield name, value


def _cooling():
    sensors = []
    chiplets = []
    for monitor in sorted((SYS_CLASS / "hwmon").glob("hwmon*")):
        driver = _read(monitor / "name")
        if driver == "k10temp":
            chiplets.extend(value for name, value in _labelled_sensors(monitor, "temp")
                            if re.fullmatch(r"Tccd\d+", name, re.IGNORECASE))
        if driver == "asusec":
            for name, value in _labelled_sensors(monitor, "temp"):
                if name in {"VRM_E", "VRM_W", "T_Sensor"} and value > 0:
                    sensors.append({"id": f"board-temp:{name}", "name": name.replace("_", " "),
                                    "value": value / 1000, "unit": "°C"})
            for name, value in _labelled_sensors(monitor, "fan"):
                if value > 0:
                    sensors.append({"id": f"board-fan:{name}", "name": name.replace("_", " "),
                                    "value": value, "unit": "RPM"})
    if chiplets:
        sensors.insert(0, {"id": "cpu-chiplet", "name": "Hottest CPU chiplet",
                           "value": max(chiplets) / 1000, "unit": "°C"})

    for name, device in _gpu_devices():
        for monitor in sorted((device / "hwmon").glob("hwmon*")):
            if _read(monitor / "name") != "amdgpu":
                continue
            for label, value in _labelled_sensors(monitor, "temp"):
                if label.lower() in {"mem", "memory", "vram"}:
                    sensors.append({"id": f"{device.name}:vram-temp", "name": f"{name} memory",
                                    "value": value / 1000, "unit": "°C"})
                    break
            rpm = _number(monitor / "fan1_input")
            if rpm is not None and rpm >= 0:
                sensors.append({"id": f"{device.name}:fan", "name": f"{name} fan",
                                "value": rpm, "unit": "RPM"})
    return sensors


def _gpu_devices():
    seen = set()
    for entry in sorted((SYS_CLASS / "drm").glob("card*")):
        if not re.fullmatch(r"card\d+", entry.name):
            continue
        device = (entry / "device").resolve()
        vendor = _read(device / "vendor")
        if not vendor or device in seen:
            continue
        seen.add(device)
        name = amd_gpu_name(device) if vendor == "0x1002" else {
            "0x10de": "NVIDIA GPU", "0x8086": "Intel GPU",
        }.get(vendor, "GPU")
        yield f"{name} ({entry.name})", device


def _pcie():
    devices = list(_gpu_devices())
    for entry in sorted((SYS_CLASS / "nvme").glob("nvme*")):
        if re.fullmatch(r"nvme\d+", entry.name):
            devices.append((_read(entry / "model") or entry.name, (entry / "device").resolve()))

    links = []
    for name, device in devices:
        if not re.fullmatch(r"[a-f\d]{4}:[a-f\d]{2}:[a-f\d]{2}\.[0-7]", device.name):
            continue
        speed = _number(device / "current_link_speed")
        width = _number(device / "current_link_width")
        if speed is None or speed <= 0 or width is None or width <= 0:
            continue
        max_speed = _number(device / "max_link_speed")
        max_width = _number(device / "max_link_width")
        links.append({"id": device.name, "name": name, "speed_gt": speed, "width": int(width),
                      "max_speed_gt": max_speed if max_speed and max_speed > 0 else None,
                      "max_width": int(max_width) if max_width and max_width > 0 else None})
    return links


def diagnostics_sample():
    return {"cooling": _cooling(), "pcie": _pcie()}

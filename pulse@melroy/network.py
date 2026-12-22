"""Read cumulative traffic and link state for physical Linux interfaces."""

from pathlib import Path

from hardware import physical_devices, read


NETWORK_PATH = Path("/sys/class/net")
COUNTERS = {
    "rx": "rx_bytes",
    "tx": "tx_bytes",
    "rx_dropped": "rx_dropped",
    "tx_dropped": "tx_dropped",
    "rx_errors": "rx_errors",
    "tx_errors": "tx_errors",
}


def read_counter(path):
    value = read(path)
    return int(value) if value.isascii() and value.isdecimal() else None


def network_samples():
    try:
        interfaces = physical_devices(NETWORK_PATH)
    except OSError:
        return []

    samples = []
    for interface in interfaces:
        status = read(interface / "operstate") or "unknown"
        counters = {
            name: read_counter(interface / "statistics" / counter)
            for name, counter in COUNTERS.items()
        }
        if counters["rx"] is None and counters["tx"] is None:
            continue

        speed = read_counter(interface / "speed")
        samples.append({
            "id": interface.name,
            "name": interface.name,
            "status": status,
            "speed_mbps": speed if status == "up" and speed else None,
            "wireless": (interface / "wireless").is_dir() or (interface / "phy80211").exists(),
            **counters,
        })
    return samples

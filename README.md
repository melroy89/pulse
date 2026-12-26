# ![](pulse@melroy/icon.png) Pulse

**See what your computer is doing, right from the Linux Mint panel.**

Pulse puts live readings in your Cinnamon panel. Click on the panel to open the pop-op which shows more details/graphs.

![Pulse on the Cinnamon panel, with compact readings for CPU, GPU, disks, network, RAM, and AI inference](docs/pulse-panel.png)

![Pulse dashboard, showing live-style graphs for CPU, GPU, disks, network, memory, and local AI generation](docs/pulse-preview.png)

## Features

- **CPU and graphics** show load, temperatures, and power
- **Disks and network** show live transfer speeds
- **Memory** shows RAM usage and pressure
- **Local AI** shows how fast your model generates

Right-click **Pulse → Configure** to choose what you see in the **Panel** and **Popup** tabs.

## Install on Linux Mint

You’ll need the **Cinnamon edition with Cinnamon 6.4 or newer**.

1. [Download Pulse](https://github.com/melroy89/pulse/archive/refs/heads/main.zip) and extract the ZIP. Find the folder named `pulse@melroy` inside it.
2. In the file manager, press **Ctrl+L**, enter `~/.local/share/cinnamon/applets/`, and copy the whole `pulse@melroy` folder there. If the `applets` folder is missing, create it inside `~/.local/share/cinnamon/`.
3. Right-click the desktop panel and choose **Applets**. Select **Pulse** and click **+** to add it.

<details>
<summary>Technical details</summary>

- The Python collector reads Linux hardware counters for CPU, memory, disks, and physical network interfaces. GPU readings come from the AMD driver or `nvidia-smi`, when available.
- Memory usage is based on available RAM. Memory pressure measures time spent waiting for memory over the last 10 seconds. **Hardware details** can also show fans, cooling sensors, PCIe links, ECC counts, and I/O pressure.
- Local inference telemetry comes from supported endpoints for llama.cpp, Unsloth Studio, vLLM, and SGLang. When both inference displays are hidden, Pulse pauses discovery and polling unless the Inference settings tab is open. Discovery mode **Off** keeps monitoring disabled even there. If a server requires a token, use **Configure → Inference → Authentication**. Tokens are stored in the desktop keyring through Secret Service (`gir1.2-secret-1` on Linux Mint).
- Pulse samples known servers and hardware needed by your panel and popup at your refresh interval. Disk temperatures, cooling and PCIe readings refresh in the background at most once every 5 seconds. They appear on the next sample after the readings are ready. Pulse checks for hardware changes every 15 seconds.
- Automatic discovery checks the Linux TCP socket tables in `/proc` every 5 seconds. It runs `ss` at startup, after listener changes or when a connection or scan fails. Pulse retries unrecognised services on common ports after 60 seconds or when it detects a new listener on that port. If the tables are unavailable, new servers may go undetected until access returns or Pulse restarts.
- When using a Studio backend, Pulse rechecks Studio authentication on the first sample after 15 seconds. Before reading a managed key, it verifies that the backend still owns the loopback socket through `/proc`, falling back to a port-specific `ss` check if the socket tables are unavailable.
- The applet supports Cinnamon on X11 and Wayland. Readings vary by hardware and driver.

Browse [the Pulse source on GitHub](https://github.com/melroy89/pulse/tree/main/pulse%40melroy).

</details>

## License

Pulse is licensed under the [GNU General Public License v3.0](LICENSE) (GPL-3.0-only).

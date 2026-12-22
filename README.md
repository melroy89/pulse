# Pulse

**See what your computer is doing, right from the Linux Mint panel.**

Is a download still running? Is a game pushing the graphics card? Is your local AI model still generating? Pulse puts live readings in your Cinnamon panel. Click them to open a dashboard with recent graphs and a closer look at each device.

![Pulse on the Cinnamon panel, with compact readings for CPU, GPU, disks, network, RAM, and AI speed](docs/pulse-panel.png)

![Pulse dashboard in simulated mode, showing live-style graphs for CPU, GPU, disks, network, memory, and local AI generation](docs/pulse-preview.png)

## What you can see

- **CPU and graphics** show load, temperatures, and power where your hardware reports them.
- **Disks and network** show live transfer speeds so you can see what’s busy.
- **Memory** shows how much RAM you’re using and whether the system is waiting for memory.
- **Local AI** shows how fast a supported model is generating. Pulse can find local servers such as Unsloth Studio and llama.cpp automatically.

Choose which readings appear in the panel and which sections appear when you click it. Right-click **Pulse** and choose **Configure**. To see the graphs in action, go to **Updates → Use simulated readings**.

## Install on Linux Mint

You’ll need the **Cinnamon edition with Cinnamon 6.8**.

1. Download and extract this project. Find the folder named `pulse@melroy` inside it.
2. In the file manager, press **Ctrl+L**, enter `~/.local/share/cinnamon/applets/`, and copy the whole `pulse@melroy` folder there. If the `applets` folder is missing, create it inside `~/.local/share/cinnamon/`.
3. Right-click the desktop panel and choose **Applets**. Select **Pulse** and click **+** to add it.

<details>
<summary>Technical details</summary>

- The Python collector reads Linux hardware counters for CPU, memory, disks, and physical network interfaces. GPU readings come from the AMD driver or `nvidia-smi`, when available.
- Memory usage is based on available RAM. Memory pressure measures time spent waiting for memory over the last 10 seconds. **Hardware details** can also show fans, cooling sensors, PCIe links, ECC counts, and I/O pressure.
- Local inference telemetry comes from supported endpoints for llama.cpp, Unsloth Studio, vLLM, and SGLang. If a server requires a token, use **Configure → Inference → Authentication**. Tokens are stored in the desktop keyring through Secret Service (`gir1.2-secret-1` on Linux Mint).
- The applet supports Cinnamon on X11 and Wayland. Readings vary by hardware and driver.

Browse [the Pulse source on GitHub](https://github.com/melroy89/pulse/tree/main/pulse%40melroy).

</details>

<div align="center">
  <img src="render_studio/ui/icon-256.png" width="96" height="96" alt="rak-render Logo" />
  <h1>rak-render</h1>
  <p>
    <strong>Hybrid Blender Batch Render Studio — Local PC &amp; Google Colab GPU</strong><br/>
    Supply your <code>.blend</code> file and destination folder (local disk or Google Drive) — run cleanly on any machine with zero reconfiguration.
  </p>

  <p>
    <a href="https://github.com/khallure/blender-render-studio/releases/latest">
      <img src="https://img.shields.io/badge/Download-RakRender--Setup--5.0.1.exe-1D5EFF?style=for-the-badge&logo=windows&logoColor=white" alt="Download Windows Installer" />
    </a>
    <a href="https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb">
      <img src="https://img.shields.io/badge/Open%20in-Google%20Colab-F9AB00?style=for-the-badge&logo=googlecolab&logoColor=white" alt="Open in Google Colab" />
    </a>
    <img src="https://img.shields.io/badge/Version-v5.0.1-16A34A?style=for-the-badge" alt="Version 5.0.1" />
    <img src="https://img.shields.io/badge/License-MIT-64748B?style=for-the-badge" alt="MIT License" />
  </p>
</div>

---

## Interface (`Swiss Workbench` v5.0.1)

`rak-render` `v5.0` introduces an original 2-zone **Swiss Workbench** layout engineered with **Uizze** (`anti-ui-slop` finish gate: `0` errors, `0` warnings) and self-hosted **`Figtree`** + **`JetBrains Mono`** typography. It opens by default in high-contrast **Warm Alabaster Light Mode** (`#F5F5F2`) and switches atomically in one click to **Warm Carbon Dark Mode** (`#141413`), inside a single-topbar frameless desktop window designed to dock neatly beside Blender.

<p align="center">
  <img src="docs/assets/ui-light-workbench.png" alt="rak-render v5.0 Swiss Workbench Light Mode UI" width="100%" />
</p>

<details open>
<summary><strong>UI Gallery &amp; Key Views</strong></summary>

| Warm Carbon Dark Mode | Google Colab GPU Auto-Bridge |
| :---: | :---: |
| <img src="docs/assets/ui-dark-mode.png" alt="rak-render Warm Carbon Dark Mode UI" width="100%" /> | <img src="docs/assets/ui-colab-bridge.png" alt="Google Colab Auto-Bridge Mode" width="100%" /> |
| *Atomic 1-click switch to calibrated `#141413` / `#1C1C1A` dark workbench surfaces.* | *Switch between Local PC and Google Colab GPU in the left sidebar without losing queue settings.* |

| Job Data Modal (Per-Job Overrides) | LAN Remote Dashboard + QR Code |
| :---: | :---: |
| <img src="docs/assets/ui-job-data.png" alt="Job Data Inspector Modal" width="100%" /> | <img src="docs/assets/ui-lan-qr.png" alt="LAN QR Code & PIN Remote Dashboard" width="100%" /> |
| *Override scene, camera, view layer, frame range/step, resolution, samples, and pre-render Python scripts.* | *Monitor progress and control queues from any phone or tablet on your Wi-Fi network with 4-digit PIN security.* |

</details>

---

## Core Features

### 1. 2-Zone Swiss Workbench Architecture
- **Left Control Workbench (`260px`):** Houses execution target switching (**`Local PC` ↔ `Colab GPU`**), Blender executable management (`+`, `Edit`, `Remove`), **1-click Blender Add-on** installation, **`AUTOMATION & REMOTE`** controls (**LAN Dashboard**, **Telegram Bot**, **After rendering**, **Schedule start**, **Sound & Alerts**), and a pinned bottom **Dispatch Dock** with active job/frame counts, hardware telemetry (`CPU`, `RAM`, `GPU`), and **`Start Render`** / **`Send & Open Colab`**.
- **Right Shot Queue Stage:** Features live search (`Search shots...`), primary queue triggers (**`Add .blend`**, **`Import Folder`**, **`Drive Link`**), **Shot Cards** with live **16:9 preview thumbnails**, color tags, drag-and-drop reordering, expandable path/sync drawers, and a docked **`CONSOLE`** bar with **`Check for Updates`** and **`Open Preview & Logs`**.

### 2. Hybrid Execution: Local PC & Google Colab GPU
- **1-Click Target Switch:** Toggle **`Local PC` ↔ `Colab GPU`** right inside the top-left `RENDER TARGET` section. Your queue, presets, and destination paths stay intact across targets and across machines.
- **Google Colab Auto-Bridge:** Stages your queue directly through your local Google Drive for Desktop mount (`G:\My Drive\...`). Click **`Send & Open Colab`**, then hit **Play (▶)** in Colab — no manual form copy-pasting required.
- **Single Clean Output Folder (No Duplicates):** Your destination folder (e.g., `G:\My Drive\Renders\Hero`) receives only **`frames/`** (rendered PNG sequence) and **`videos/`** (encoded MP4 + mixed VSE audio). Zero duplicate staging copies bloat your local disk or Drive quota.

### 3. Automatic `.blend` Inspection & Shot Queue Controls
- **Auto-Inspect on Drop:** Drag and drop `.blend` files onto the queue stage (or click **`Add .blend`**) to inspect **Scenes**, **View Layers**, **Cameras / Multi-Cam Setup**, **Frame Start/End/Step**, **Resolution & Scale %**, **Render Engine**, and **Blender version** automatically.
- **Queue Import & Export:** Load **`.json`** or **`.txt`** batch queues, save portable queue backups, export standalone **`.bat`**, **`.sh`**, or prefilled **`.ipynb`** Colab notebooks, and download live `.txt` render logs.
- **Pre-Render Python Scripts & Scheduler:** Run trusted custom `.py` scripts inside Blender's headless `bpy` context (per-job or global), arm delayed or clock-time scheduled starts, and configure post-render power actions (**None / Sleep PC / Hibernate PC / Shutdown PC**).

### 4. Remote Monitoring & Control (LAN QR & 24/7 Telegram Bot)
- **Wi-Fi / LAN Web Dashboard:** Toggle on at any time without restarting the app. Generates a self-contained **QR Code** and **4-digit PIN**, with optional **View-Only Mode** to block remote edits or stops.
- **24/7 Telegram Bot + Discord Webhook:** Instant **1-time 6-digit PIN pairing** (`/pair <PIN>` — no manual Chat ID lookup needed), live polling while the studio runs, and full remote commands:
  `/status` · `/start` · `/pause` · `/resume` · `/stop` · `/screenshot` · `/action sleep|shutdown|none` · `/commands`

### 5. Cross-PC Reliability, Auto-Updater & Bug Shields
- **Cross-PC Windows Fixes (`v5.0+`):** STA-marshaled WinForms/OpenFolder native file dialogs (slash-free filters so dialogs open reliably on any Windows workstation), WebView2 file downloads enabled cleanly for all JSON/TXT/BAT/SH/IPYNB exports, isolated Edge `--app` fallback user-data profile, and per-user WebView2 cache paths.
- **Windows Installer + In-App Auto-Updater:** Distributed as a lightweight setup package (**`RakRender-Setup-5.0.1.exe`**) with **`Check for Updates` → `Update Now`** backed by GitHub Releases.
- **Built-in Reliability Guards:**
  - **Blender 5.2+ Main Output Shield:** Audits scenes with disabled `use_file_output` and safely re-enables output during render so jobs never finish silently empty.
  - **Strict Version & Worker Safety:** Uses integer tuple comparison to prevent false version mismatch warnings, forces `use_overwrite=True` and `use_placeholder=False` in the render worker, and applies adaptive per-frame watchdog timeouts (`avg × 3.0`).
  - **Auto-Resume, Audio VSE, Blackdetect & Crash Recovery:** Skips completed PNGs (`> 10 KB`), mixes VSE audio into `_master.mp4` (`H.264 bt709 +faststart`), stops early on missing packed textures or black frames, and automatically retries crashed frames up to `2` times.

---

## Usage Guide

### 1. Windows Installation (Recommended)
1. Open the [**Latest GitHub Release**](https://github.com/khallure/blender-render-studio/releases/latest).
2. Download and run **`RakRender-Setup-5.0.1.exe`**.
3. Launch **rak-render** from the Start Menu or Desktop shortcut. Whenever a new version is published, click **`Update Now`** in the top banner to upgrade in place while keeping your settings.

> **macOS / Linux or running from source (Python 3.9+):**
> ```bash
> git clone https://github.com/khallure/blender-render-studio.git
> cd blender-render-studio
> python -m render_studio.cli ui
> ```
> On Windows without installing the `.exe`, double-click [`Buka_Render_Studio.bat`](Buka_Render_Studio.bat) or [`Buka_Render_Studio_LAN.bat`](Buka_Render_Studio_LAN.bat).

---

### 2. Rendering on Your Local PC (`Local PC`)
1. Confirm the `RENDER TARGET` switch in the left sidebar is set to **`Local PC`** (automatically matches each `.blend` file to the best installed Blender version by default).
2. Drag and drop one or more **`.blend`** files onto the right shot stage, or click **`Add .blend`** / **`Import Folder`**.
3. Click the **pencil icon (`Edit job data`)** on any shot card to adjust:
   - **Output path:** a local folder (e.g. `D:\Renders\SceneA`) or Google Drive Desktop folder (`G:\My Drive\Renders\SceneA`).
   - **Camera, Scene, View Layer, Frame Range/Step, Width/Height/Scale %, Quality Preset, Samples**, or **Pre-Render `.py` Script**.
4. Click **`Start Render`** at the bottom of the left sidebar.

---

### 3. Rendering on Google Colab GPU (`Colab GPU Auto-Bridge`)
Ideal when your local GPU driver is outdated (e.g., NVIDIA `< 580` for Blender 5.3+) or for offloading heavy Cycles queues to cloud GPUs (**G4** / **L4** / **T4**):
1. Ensure **Google Drive for Desktop** is mounted locally (typically `G:\My Drive\`).
2. Switch `RENDER TARGET` in the left sidebar to **`Colab GPU`**.
3. Select your Drive mount from the dropdown (or click **Browse**) and click **`Enable Bridge`**.
4. Add your `.blend` file(s) and set each **Output path** to your destination folder (e.g. `G:\My Drive\Renders\Hero`).
5. Click **`Send & Open Colab`** — `rak-render` stages your queue into the Drive Bridge and opens [`Blender_Render_Studio.ipynb`](Blender_Render_Studio.ipynb).
6. In Google Colab: select `Runtime → Change runtime type` (**G4** fastest, **L4** balanced, **T4** most economical; avoid A100/TPU) → click **Play (▶)** → click **Allow** when prompted for Google Drive access.
7. Rendered PNG frames and final `.mp4` videos land cleanly in your destination folder (`frames/` and `videos/`).

---

### 4. Sending Scenes Directly from Blender (`rak-render Bridge`)
1. Click **`Install Add-on`** / **`Blender Add-on Ready`** in the left sidebar of `rak-render`.
2. Restart any open Blender instance.
3. In Blender, open **Properties → Render → rak-render** to use:
   - **`Send to Local Studio Queue`** (packs textures, saves the `.blend`, and queues it directly in `rak-render`).
   - **`Open Colab GPU Render`**.

---

### 5. Remote Control from Mobile (LAN QR & Telegram Bot)
- **Wi-Fi / LAN Dashboard:** under **`AUTOMATION & REMOTE`** in the left sidebar, click **LAN Dashboard (`Off` / QR icon)** → toggle **Enable Wi-Fi / LAN Web Dashboard** on (optionally enable *View-Only Mode*) → scan the **QR Code** with your phone or enter the shown URL and 4-digit PIN.
- **Telegram Bot:** under **`AUTOMATION & REMOTE`**, click **Telegram Bot (`Configure`)** → paste your `@BotFather` bot token → click **Generate 6-Digit PIN** → send `/pair <PIN>` to your bot on Telegram → control renders with `/status`, `/screenshot`, `/pause`, `/resume`, or `/stop`.

---

### 6. CLI & Cross-PC Portability
Every engine capability is also scriptable from the terminal:

```bash
# Inspect GPU, installed Blender versions, FFmpeg, and Google Drive readiness
python -m render_studio.cli doctor

# Launch desktop UI (add --lan for Wi-Fi QR access)
python -m render_studio.cli ui
python -m render_studio.cli ui --lan

# Render a single .blend file (local path or Google Drive link)
python -m render_studio.cli render \
  --input "C:\Projects\hero_scene.blend" \
  --output "G:\My Drive\Renders\hero_scene" \
  --backend local \
  --preset opsi_a_studio \
  --frames "1..120" \
  --retries 2

# Execute a saved batch queue (.json or .txt)
python -m render_studio.cli queue --file "my_queue.json" --backend local
```

You can also export standalone **`.BAT`**, **`.SH`**, or prefilled **`.ipynb`** Colab notebooks from **Settings (`⚙`) → Scripts & .ipynb**, or follow [`CONTINUE_WITH_AI.md`](CONTINUE_WITH_AI.md) to set up on another workstation.

---

## Project Structure

```text
├── render_studio/           # Core render engine, Web UI server, Drive Bridge, Updater, Telegram Bot & QR SVG
│   ├── ui/                  # Swiss Workbench UI (HTML/CSS/JS, self-hosted Figtree, SVG sprite)
│   └── blender_scripts/     # Headless Blender bpy audit & render worker scripts
├── blender_addon/           # "rak-render Bridge" Blender add-on
├── installer/               # PyInstaller spec, Inno Setup script (.iss), & canonical icon master
├── scripts/                 # Multi-size icon generator & Windows installer build script
├── docs/assets/             # Official UI screenshots for documentation
├── tests/                   # Unit test & real Blender E2E test suite
└── Blender_Render_Studio.ipynb  # Zero-setup Google Colab GPU notebook
```

## Building the Windows Installer from Source

Requires **Python 3.12**, **`uv`**, and **Inno Setup 6**:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows_installer.ps1
```

Outputs the packaged app in `dist\RakRender\` and setup installer at `dist\installer\RakRender-Setup-5.0.1.exe`.

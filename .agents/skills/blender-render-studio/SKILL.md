---
name: blender-render-studio
description: >-
  Portable hybrid Blender render workflow across local PCs and Google Colab GPU.
  Use whenever the user gives a .blend file (local path or Google Drive link/ID)
  and an output folder (local path, Google Drive Desktop sync folder, or Google
  Drive link/ID) and wants to render, auto-resume, queue overnight batches, check
  PC render readiness, export batch scripts, or launch Blender Render Studio on any computer.
---

# Blender Render Studio v2.0 — AI Operator Guide

Use `khallure/blender-render-studio` (`render_studio`) as the single engine whenever the user asks to render a Blender project (single or batch queue) from/to Local or Google Drive.

## 1. Locate Engine or Zero-Setup Colab Link

1. Check if `render_studio` is available locally (`~/Videos/blender-render-studio` or workspace).
   - If present and remote exists: `git pull --ff-only origin main`.
   - For **cloud GPU** without local install, open the 1-click Colab notebook:
     `https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb`

## 2. Inspect Hardware & Choose Backend (`local` vs `colab`)

Run first when executing locally:
```bash
python -m render_studio.cli doctor --json
```
- **Local PC GPU (`local`):** Recommended if a compatible NVIDIA RTX GPU + Blender matching `.blend` version is present (warn clearly if Blender 5.3 + NVIDIA driver `< 580`, offering `--allow-cpu` or Google Colab).
- **Google Colab GPU (`colab`):** Recommended for heavy scenes, overnight queues, or weak PCs. GPU tier ranking: **G4** > **L4** > **T4**. **Avoid A100/V100** and never pick TPU.

## 3. Execute, Queue, Override, or Launch UI

### Option A — Local CLI Render / Queue
```bash
python -m render_studio.cli render \
  --input "<path_or_drive_link>" \
  --output "<folder_or_drive_desktop_path>" \
  --backend local \
  --preset opsi_a_studio \
  --retries 2 \
  --on-error skip
```
Supported optional overrides: `--resolution-scale <10..200>`, `--samples <N>`, `--scene "<SceneName>"`, `--frames "1..120"`, `--post-action {none,sleep,hibernate,shutdown}`, `--allow-cpu`.

For multiple jobs:
```bash
python -m render_studio.cli queue --file "<queue.txt_or_json>" --backend local
```

### Option B — Launch Visual Web UI (Local or LAN with PIN)
```bash
python -m render_studio.cli ui
python -m render_studio.cli ui --lan
```

### Option C — Drive Google Colab 1-Click Notebook (via Browser Subagent)
Generate exact form fields first:
```bash
python -m render_studio.cli colab-link --input "<src>" --output "<dst>"
```
Then drive `Blender_Render_Studio.ipynb` via `browser` subagent:
1. Switch `Runtime -> Change runtime type` to **G4**, **L4**, or **T4** BEFORE running.
2. Fill Form fields (`INPUT_BLEND`, `OUTPUT_FOLDER`, or `MULTI_JOB_QUEUE`) + optional overrides and click Play.
3. Wait for the user to click **Allow** on Google Drive OAuth (never bypass OAuth).
4. Monitor via `schedule` until `{TAG}_ALL_DONE_VERIFIED=TRUE` or `GUARD_STOPPED|...`, confirming runtime disconnects cleanly (`Reconnect`).

## 4. Safety & Accuracy Rules

- Never execute real OS shutdown/sleep during automated testing.
- Auto-resume by re-running targeting the same output folder — existing frames `> 10 KB` are automatically skipped.
- Explain technical terms briefly in casual Bahasa Indonesia when talking to the user.

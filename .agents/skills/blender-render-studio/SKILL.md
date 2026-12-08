---
name: blender-render-studio
description: >-
  Portable hybrid Blender render workflow across local PCs and Google Colab GPU.
  Use whenever the user gives a .blend file (local path or Google Drive link/ID)
  and an output folder (local path, Google Drive Desktop sync folder, or Google
  Drive link/ID) and wants to render, auto-resume, queue overnight batches, check
  PC render readiness, or launch Blender Render Studio on any computer.
---

# Blender Render Studio — AI Operator Guide

Use `khallure/blender-render-studio` (`render_studio`) as the single engine whenever the user asks to render a Blender project (single or batch queue) from/to Local or Google Drive.

## 1. Locate Engine or Zero-Setup Colab Link

1. Check if `render_studio` is available in the current workspace or cloned nearby (`~/Videos/blender-render-studio`).
   - If present and remote exists, update cleanly: `git pull --ff-only origin main`.
   - If the user's PC has no clone yet and wants **cloud GPU**, open the 1-click Colab notebook directly:
     `https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb`
   - If running on the user's PC, clone `https://github.com/khallure/blender-render-studio.git` (zero pip dependencies required!).

## 2. Inspect Hardware & Choose Backend (`local` vs `colab`)

Run first when executing locally:
```bash
python -m render_studio.cli doctor --json
```
- **Local PC GPU (`local`):** Recommended if a compatible NVIDIA RTX GPU + Blender matching `.blend` version is present (check `warnings` — e.g. Blender 5.3 requires NVIDIA driver `>= 580`; if older, warn the user in simple language and offer `--allow-cpu` or **Google Colab GPU**).
- **Google Colab GPU (`colab`):** Recommended for heavy scenes, overnight queues, or PCs without a strong GPU. GPU tier ranking: **G4** (fastest) > **L4** (balanced) > **T4** (cheapest CU). **Avoid A100/V100** (0 RT cores) and never pick TPU.

## 3. Execute or Queue Renders

### Option A — Local Execution (with Auto-Resume & MP4 Pack)
```bash
python -m render_studio.cli render \
  --input "<path_or_drive_link>" \
  --output "<folder_or_drive_desktop_path>" \
  --backend local \
  --preset opsi_a_studio
```
Add `--allow-cpu` only when the user approves CPU fallback or no compatible GPU exists.

For multiple jobs:
```bash
python -m render_studio.cli queue --file "<queue.txt>" --backend local
```

### Option B — Launch Visual Web UI on PC
```bash
python -m render_studio.cli ui
```

### Option C — Drive Google Colab 1-Click Notebook (via Browser Subagent)
Generate exact form fields first:
```bash
python -m render_studio.cli colab-link --input "<src>" --output "<dst>"
```
Then drive `https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb` via the `browser` subagent:
1. Switch `Runtime -> Change runtime type` to the user's preferred GPU (**G4**, **L4**, or **T4**) BEFORE running.
2. Fill Form fields (`INPUT_BLEND`, `OUTPUT_FOLDER`, or `MULTI_JOB_QUEUE`) and click Play.
3. Wait for the user to click **Allow** on Google Drive OAuth (never attempt to bypass OAuth).
4. Monitor via `schedule` until `{TAG}_ALL_DONE_VERIFIED=TRUE` or `GUARD_STOPPED|...`, verifying runtime auto-disconnects (`Reconnect`) when finished.

## 4. Safety & Accuracy Rules

- Never guess Drive contents or frame counts; verify against `00_FINAL_SUMMARY.json`, `00_STOP_REPORT.json`, or `*_ALL_DONE_VERIFIED=TRUE`.
- Auto-resume simply by re-running the exact same command/form targeting the same output folder — existing frames `> 10 KB` are automatically skipped.
- Explain technical terms briefly in casual Bahasa Indonesia when talking to the user.

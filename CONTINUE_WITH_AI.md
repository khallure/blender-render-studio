# CONTINUE WITH AI (Multi-PC Portability Runbook) — rak-render

When moving to a new computer, you can get started in two ways:

### Option A — Windows Desktop Installer (Easiest)
Download and run **`RakRender-Setup-5.0.1.exe`** from [**GitHub Releases**](https://github.com/khallure/blender-render-studio/releases/latest) (includes built-in auto-updates).

### Option B — Clone Repository + Run via Python / CLI (Windows, macOS, Linux)
```bash
git clone https://github.com/khallure/blender-render-studio.git
cd blender-render-studio
```

Install the portable AI assistant skill on that machine:
- **Windows (PowerShell):** `.\install_ai_skill.ps1`
- **macOS / Linux:** `./install_ai_skill.sh`

Check hardware/Blender readiness and launch **`rak-render`**:
```bash
python -m render_studio.cli doctor
python -m render_studio.cli ui
```

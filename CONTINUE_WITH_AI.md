# CONTINUE WITH AI (Multi-PC Portability Runbook)

Ketika pindah ke komputer baru, cukup clone repo ini (atau install skill-nya):

```bash
git clone https://github.com/khallure/blender-render-studio.git
cd blender-render-studio
```

Lalu pasang skill ke AI Assistant lokal (Antigravity / Codex):
- **Windows (PowerShell):** `.\install_ai_skill.ps1`
- **macOS / Linux:** `./install_ai_skill.sh`

Cek kesiapan mesin baru:
```bash
python -m render_studio.cli doctor
```

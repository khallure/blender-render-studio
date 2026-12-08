# CONTINUE WITH AI (Multi-PC Portability Runbook)

Ketika pindah ke komputer baru, cukup clone repo ini (zero dependency):

```bash
git clone https://github.com/khallure/blender-render-studio.git
cd blender-render-studio
```

Pasang skill AI di PC tersebut:
- **Windows (PowerShell):** `.\install_ai_skill.ps1`
- **macOS / Linux:** `./install_ai_skill.sh`

Cek kesiapan mesin & buka Web UI:
```bash
python -m render_studio.cli doctor
python -m render_studio.cli ui
```

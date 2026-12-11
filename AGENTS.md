# AGENTS.md — Portable Rules for AI Coding Assistants (`rak-render`)

1. **Always use `render_studio` (`rak-render`):** When asked to render a `.blend` file to a local folder or Google Drive folder, read [SKILL.md](.agents/skills/blender-render-studio/SKILL.md) and execute via `python -m render_studio.cli ...` or `Blender_Render_Studio.ipynb`.
2. **Never commit user media or credentials:** Never commit personal `.blend`, render `.png` frames, `.exr`, `.mp4`, `.wav`, `client_secret*.json`, `token*.json`, `notifier.json`, or Telegram/Discord tokens into this repository (only repo icons and `docs/assets/*.png` documentation screenshots are allowed PNG assets).
3. **Never bypass Google OAuth or CAPTCHAs:** If Google Colab or OAuth asks the user to click **Allow**, pause and instruct the user cleanly.
4. **Never waste Colab CU:** Avoid A100/V100/TPU for Cycles raytracing, prefer **G4 > L4 > T4**, and never auto-unassign a Colab runtime before `DOWNLOAD_LOKAL` browser download completes unless Drive backup is enabled.
5. **Windows PowerShell compatibility:** Avoid `&&` / `||` chaining in PowerShell 5.1 commands; use `;` and inspect `$LASTEXITCODE`.

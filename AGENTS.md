# AGENTS.md — Portable Rules for AI Coding Assistants

1. **Always check this repo's workflow first:** When asked to render a `.blend` file to a local folder or Google Drive folder, use `render_studio` (`python -m render_studio.cli ...` or `Blender_Render_Studio.ipynb`). Read [SKILL.md](.agents/skills/blender-render-studio/SKILL.md) before acting.
2. **Never commit user media or credentials:** Never commit `.blend`, `.png`, `.exr`, `.mp4`, `.wav`, `client_secret*.json`, or `token*.json` files into this repository.
3. **Never bypass Google OAuth or CAPTCHAs:** If Google Colab or OAuth asks the user to click **Allow**, pause and instruct the user cleanly.
4. **Never waste Colab CU:** Always warn against A100/V100/TPU for Cycles raytracing, prefer **G4 > L4 > T4**, and never auto-unassign a Colab runtime before `DOWNLOAD_LOKAL` browser download completes unless Drive backup is enabled.
5. **Windows PowerShell compatibility:** Avoid `&&` / `||` chaining in PowerShell 5.1 commands; use `;` and inspect `$LASTEXITCODE`.

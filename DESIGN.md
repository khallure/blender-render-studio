# DESIGN.md — rak-render v5.0.1 Design System ("Swiss Workbench")

## 1. Product Mode & Visual Direction
- **Product:** `rak-render` — Hybrid Blender batch render queue desktop studio (`Local PC` + `Google Colab GPU Auto-Bridge`) + LAN web remote.
- **Visual Authority (Uizze Design Contract):** Original **Swiss Workbench** 2-zone layout inspired by Dieter Rams / Swiss editorial hardware clarity and Uizze's anti-slop craft laws. Default **Light Mode** on launch with 1-click **Dark Mode** persistence.
- **Language:** **100% English** across every visible surface.

## 2. Color System (1 Locked Cobalt Accent + 1 Warm Neutral Grey Family)

### Light Mode (Default — Swiss Daylight Alabaster)
- `--bg`: `#F5F5F2` (main queue stage ground, warm alabaster)
- `--surface`: `#FFFFFF` (left workbench sidebar, frameless top bar, shot cards, docked console bar, modals)
- `--surface-subtle`: `#EFEFE9` (segmented track, mono metadata chips, thumbnail placeholder, subtle modal group surfaces)
- `--surface-hover`: `#E6E6DF`
- `--border`: `#DFDFD8` (`1px` structural hairlines & separators)
- `--border-strong`: `#CBCBC2`
- `--ink`: `#151618` (primary text & headings)
- `--ink-dim`: `#494E58` (secondary labels & control values)
- `--ink-muted`: `#636976` (supporting hints & mono telemetry, > 4.8:1 on `#F5F5F2` and `#FFFFFF`)
- `--accent`: `#1D5EFF` (`--accent-hover`: `#154EE0`, `--accent-ink`: `#FFFFFF` — matches Glossy Ribbon blue dot, primary CTA & checked switches)
- `--accent-tint`: `rgba(29, 94, 255, 0.10)`
- `--ok`: `#137A4B`, `--ok-bg`: `#E6F5ED`
- `--warn`: `#A85E0A`, `--warn-bg`: `#FEF4E6`
- `--err`: `#C62828`, `--err-bg`: `#FDECEC`

### Dark Mode (`[data-theme="dark"]` — Warm Carbon)
- `--bg`: `#141413`, `--surface`: `#1C1C1A`, `--surface-subtle`: `#252522`, `--surface-hover`: `#2E2E2A`
- `--border`: `#2E2E2A`, `--border-strong`: `#42423C`
- `--ink`: `#F2F2EE`, `--ink-dim`: `#B5B5AE`, `--ink-muted`: `#8E8E87`
- `--accent`: `#3B7BFF`, `--accent-hover`: `#528BFF`, `--accent-ink`: `#FFFFFF`
- `--ok`: `#34C77B`, `--warn`: `#E5A44D`, `--err`: `#EF6B6B`

## 3. Self-Hosted Typography
- **UI & Headings (`--font-sans`):** `Figtree` variable WOFF2 (`render_studio/ui/fonts/figtree-latin.woff2`, weights `400–700`).
- **Paths, Chips, Telemetry & Logs (`--font-mono`):** `JetBrains Mono` (`400`, `500`, `render_studio/ui/fonts/jetbrains-mono-*.woff2`, `tabular-nums`).

## 4. Strict Shape Lock & Spatial Architecture
- **Allowed Corner Radii:** Strictly `{0, 6, 8, 12, 999}` px across all stylesheets (verified mechanically by `uizze-anti-ui-slop/scripts/count-finish.mjs`):
  - `999px`: pill switches, active color dot, status indicator dots, `[Sun | Moon]` pill wrapper.
  - `12px`: Shot Cards, empty dropzone, modals, modal banners.
  - `8px`: buttons, inputs, selects, segmented track, thumbnail frames, modal groups, console log blocks.
  - `6px`: version pill, mono metadata chips (`1–240`, `CYCLES`, `MainCam`, `1920×1080`), `CONSOLE` badge, compact icon buttons.
- **2-Zone Layout:**
  - **Left Sidebar (`260px`):** Brand header (Glossy Ribbon `icon-64.png`, `rak-render`, `v__VER__`), `RENDER TARGET` (`Local PC | Colab GPU`, Blender/Bridge picker, add-on status chip), `AUTOMATION & REMOTE` (`LAN Dashboard`, `Telegram Bot`, `After rendering`, `Schedule start`, `Sound & Alerts`), and pinned **Dispatch Dock** (`X active jobs · Y frames`, full-width cobalt `Start Render` CTA, mono CPU/RAM/GPU strip).
  - **Right Queue Stage:** Slim `48px` frameless draggable topbar (`Queue Name`, `Open`, `Save`, `[Light | Dark]` switch, `History`, `Settings`, native `- □ ×`), action bar (`Search shots...`, `+ Add .blend`, `Import Folder`, `Drive Link`), scrollable Shot Card list with thumbnail previews, and docked bottom `CONSOLE` strip.
- **Zero Slop Rules:** Zero gradients, zero glows, zero glassmorphism (`backdrop-filter`), zero emojis in chrome, zero nested bordered cards inside modals (`border: 0` on `.jd-group`).

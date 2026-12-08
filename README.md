# Blender Render Studio v2.0

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb)

Sistem render Blender **portabel & hybrid** (Cloud Google Colab GPU + PC Lokal) — tinggal kasih **1) file `.blend` mana yang mau dirender** dan **2) folder tujuan hasilnya** (bisa dari **Lokal PC** maupun **Google Drive**), langsung jalan di komputer mana saja tanpa setting ulang.

---

## 4 Cara Pakai (Pilih yang Paling Nyaman)

### 1. 1-Klik Web Google Colab (0 Install di PC Mana Saja)
- Buka: `https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb`
- Pilih GPU **Runtime → Change runtime type** (**G4** tercepat, **L4** seimbang, **T4** paling hemat CU; hindari A100/TPU).
- Isi **INPUT_BLEND** & **OUTPUT_FOLDER** (link Google Drive atau `UPLOAD_LOKAL` / `DOWNLOAD_LOKAL`) → klik **Play (▶)**.

### 2. Launcher Web UI Studio di PC Lokal
- **Mode PC Lokal:** klik 2x [`Buka_Render_Studio.bat`](Buka_Render_Studio.bat) (macOS/Linux: `./buka_render_studio.sh`).
- **Mode Wi-Fi / LAN (pantau & kontrol dari HP lewat PIN 4 digit):** klik 2x [`Buka_Render_Studio_LAN.bat`](Buka_Render_Studio_LAN.bat) atau jalankan `python -m render_studio.cli ui --lan`.
- Fitur Web UI v2.0: Kartu antrean visual, **Import 1 Folder `.blend`**, naik/turun urutan, per-job override (`Scale %`, `Samples`, `Scene`, `Frames`), **Live Frame Preview**, **Pause Halus / Resume**, **Pemulihan Sesi Terputus**, monitor GPU/VRAM/RAM live, simpan/muat `.JSON`, ekspor `.BAT`/`.SH`, riwayat render, & aksi selesai (*Sleep / Hibernate / Shutdown*).

### 3. Add-on Langsung di Dalam Blender (`blender_addon/send_to_render_studio.py`)
1. Di Blender: `Edit -> Preferences -> Add-ons -> Install from Disk` → pilih `blender_addon/send_to_render_studio.py`.
2. Di **Properties → Render → Blender Render Studio v2.0** (atau menu atas `Render`), klik **Kirim ke Render Studio UI Lokal** (otomatis `Pack All` tekstur + Save dulu!) atau **Buka Google Colab GPU**.

### 4. Lewat Chat AI (Antigravity / Codex)
Jalankan sekali `./install_ai_skill.ps1` (Windows) atau `./install_ai_skill.sh` (macOS/Linux) di PC mana pun agar AI otomatis menguasai sistem ini.

---

## Keunggulan Sistem Render v2.0

- **Smart Auto-Retry & Skip-on-Error:** jika Blender mendadak crash/hang, sistem otomatis mencoba ulang hingga 2x tepat di frame yang terhenti; jika masih bermasalah di mode batch semalaman, `on_job_error="skip"` otomatis lanjut ke project antrean berikutnya agar job lain tetap selesai.
- **Notifikasi & Kontrol HP (Telegram Bot & Discord Webhook):** jalan di **Google Colab MAUPUN PC Lokal**! Kirim notifikasi start, benchmark PNG, progress 25/50/75%, alert error, dan link Google Drive selesai, plus kontrol jarak jauh dari HP: `/status`, `/preview`, `/pause`, `/resume`, `/stop`.
- **Full Pipeline Blender:** Auto-deteksi versi `.blend`, Compositor + **AgX** utuh, mix audio VSE ke `_audio.wav`, auto-pack `_master.mp4` (`H.264 CRF 14 bt709 +faststart`) + `blackdetect`, Auto-Resume frame yang belum ada, dan Safety Guard anti frame hitam/rusak.

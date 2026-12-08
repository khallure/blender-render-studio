# Blender Render Studio

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb)

Sistem render Blender **portabel & hybrid** — tinggal kasih tahu **1) file `.blend` mana yang mau dirender** dan **2) folder tujuan hasilnya** (bisa dari **Lokal PC** maupun **Google Drive**), langsung jalan di komputer mana saja tanpa setting ulang.

---

## 3 Cara Pakai (Pilih yang Paling Nyaman)

### Cara 1 — 1-Klik Web Google Colab (0 Install di PC Mana Saja)
Cocok saat pakai laptop kentang, PC warnet/kantor, atau ditinggal tidur:
1. Klik tombol **Open In Colab** di atas (atau buka bookmark: `https://colab.research.google.com/github/khallure/blender-render-studio/blob/main/Blender_Render_Studio.ipynb`).
2. Pilih GPU di menu **Runtime → Change runtime type** (**G4** tercepat, **L4** seimbang, **T4** paling hemat CU; hindari A100/TPU).
3. Isi **INPUT_BLEND** & **OUTPUT_FOLDER** (link Google Drive atau ketik `UPLOAD_LOKAL` / `DOWNLOAD_LOKAL`), lalu klik **Play (▶)**.

### Cara 2 — Launcher Web UI di PC Lokal
Cocok untuk pilih file/folder pakai tombol *Browse*, render langsung di GPU PC, atau kirim config ke Colab:
- **Windows:** klik 2x [`Buka_Render_Studio.bat`](Buka_Render_Studio.bat)
- **macOS / Linux:** jalankan `./buka_render_studio.sh`
- **Dari Terminal:**
  ```bash
  git clone https://github.com/khallure/blender-render-studio.git
  cd blender-render-studio
  python -m render_studio.cli ui
  ```

### Cara 3 — Lewat Chat AI (Antigravity / Codex)
1. Di PC baru, jalankan sekali `./install_ai_skill.ps1` (Windows) atau `./install_ai_skill.sh` (macOS/Linux) agar AI di PC tersebut otomatis kenal sistem ini.
2. Setelah itu cukup chat ke AI:
   > *"Render file ini `[path atau link Drive]` ke folder ini `[path atau link Drive]`."*

---

## Kombinasi File & Folder Tujuan yang Didukung

| Input `.blend` | Output Tujuan | Jalan di PC Lokal | Jalan di Google Colab GPU |
| :--- | :--- | :--- | :--- |
| **Path Lokal** (`C:\...\.blend`) | **Folder Lokal** (`D:\...\Hasil`) | Langsung jalan (0 setup) | Ketik `UPLOAD_LOKAL` => `DOWNLOAD_LOKAL` (atau pakai Drive Desktop) |
| **Link Google Drive** (`drive.google.com/file/d/...`) | **Link Folder Drive** (`drive.google.com/drive/folders/...`) | Pakai folder `G:\My Drive\...`, file publik, atau `auth-drive` 1x | Langsung jalan otomatis (1 klik **Allow**) |
| **Link Google Drive** | **Folder Lokal** | Langsung untuk file publik / `auth-drive` | Isi link Drive => `DOWNLOAD_LOKAL` (auto-download ZIP) |
| **Path Lokal** | **Link Folder Drive** | Pakai folder `G:\My Drive\...` atau `auth-drive` 1x | Isi `UPLOAD_LOKAL` => link folder Drive tujuan |

---

## Fitur Otomatis di Balik Layar

- **Auto-Deteksi Versi `.blend`:** membaca header file (raw, gzip, zstd) dan otomatis memilih/mengunduh versi Blender yang cocok di Colab maupun PC lokal.
- **Full Compositor + AgX + Audio VSE:** Compositor dijalankan aman di CPU, warna **AgX** tetap utuh, audio VSE otomatis di-mix ke `_audio.wav`, dan seluruh frame PNG otomatis dipak menjadi `_master.mp4` (`H.264 CRF 14 bt709 +faststart`) lengkap dengan cek frame hitam (`blackdetect`).
- **Auto-Resume Sejati:** jika terputus/dibatalkan di frame ke-73, jalankan ulang saja job yang sama — sistem membaca isi folder tujuan dan melanjutkan tepat dari frame yang belum ada.
- **Safety Guard (Anti-Rugi):** otomatis berhenti aman & menulis `00_STOP_REPORT.json` + mematikan runtime Colab jika ada tekstur hilang, node rusak, benchmark hitam/gelap, atau render melambat/macet.
- **Mode Antrean Banyak File:** isi `MULTI_JOB_QUEUE` dengan format `Label :: Input => Output` untuk merender banyak project berurutan semalaman.

---

## Cek Kesehatan PC (`doctor`) & CLI Cepat

```bash
python -m render_studio.cli doctor
python -m render_studio.cli render --input "C:\scene.blend" --output "C:\Hasil" --allow-cpu
python -m render_studio.cli colab-link --input "https://drive.google.com/file/d/..." --output "https://drive.google.com/drive/folders/..."
```

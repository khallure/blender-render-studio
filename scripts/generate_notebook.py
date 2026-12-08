from __future__ import annotations

import json
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NB_PATH = os.path.join(REPO_ROOT, "Blender_Render_Studio.ipynb")


def build_notebook() -> dict:
    cell0_md = [
        "# 🎬 Blender Render Studio v2.0 (1-Klik Cloud GPU)\n",
        "\n",
        "Render file `.blend` Anda di komputer mana saja tanpa install Blender atau setting ulang.\n",
        "\n",
        "### Cara Pakai (3 Langkah)\n",
        "1. **Pilih GPU terbaik:** menu `Runtime` -> `Change runtime type` -> pilih **G4** (tercepat), **L4**, atau **T4** (hemat CU). *Hindari A100/V100 (tidak punya RT Cores) & jangan pilih TPU.*\n",
        "2. **Isi Form di Sel 1:** tempel link/ID Google Drive (atau ketik `UPLOAD_LOKAL` / `DOWNLOAD_LOKAL`), atur kualitas / notifikasi Telegram jika mau.\n",
        "3. **Klik tombol Play (▶):** jika memakai Google Drive, klik **Allow** saat jendela izin Google muncul. Runtime otomatis mati ketika antrean selesai.\n",
        "\n",
        "| GPU Colab | Kecepatan Blender Cycles | Estimasi Biaya CU | Rekomendasi |\n",
        "| :--- | :--- | :--- | :--- |\n",
        "| **G4 (Blackwell)** | Paling ngebut (~4-6x T4) | ~8.7-10 CU/jam | Project berat / butuh cepat |\n",
        "| **L4** | Cepat (~2-2.5x T4) | ~1.5-4.8 CU/jam | Seimbang cepat & hemat |\n",
        "| **T4** | Stabil | ~1.1-2.0 CU/jam | Paling hemat CU (cocok ditinggal tidur) |\n",
        "| **A100 / V100** | Boros untuk raytracing | ~10.5+ CU/jam | **Hindari** (0 RT Cores) |\n",
    ]

    cell1_code = '''#@title 🎬 Blender Render Studio v2.0 — Isi File & Folder Lalu Klik Play ▶ { display-mode: "form" }
#@markdown ### 1. Target Tunggal (atau kosongkan jika mengisi MULTI_JOB_QUEUE di bawah)
INPUT_BLEND = "" #@param {type:"string"}
OUTPUT_FOLDER = "" #@param {type:"string"}
JOB_LABEL = "" #@param {type:"string"}

#@markdown ---
#@markdown ### 2. Mode Antrean Banyak File (Opsional — 1 baris = 1 project)
#@markdown Format: `Label :: Link/ID_Blend => Link/ID_Folder`
MULTI_JOB_QUEUE = "" #@param {type:"string"}

#@markdown ---
#@markdown ### 3. Kualitas, Override & Perlindungan Otomatis
QUALITY_PRESET = "opsi_a_studio" #@param ["opsi_a_studio", "draft_fast", "ultra_final", "preserve_blend"]
CAMERA_MODE = "auto" #@param ["auto", "active_only", "all_cameras"]
FRAME_RANGE = "" #@param {type:"string"}
RESOLUTION_SCALE = 100 #@param {type:"integer"}
CUSTOM_SAMPLES = 0 #@param {type:"integer"}
SCENE_NAME = "" #@param {type:"string"}
SAFETY_GUARD = True #@param {type:"boolean"}
MAX_CRASH_RETRIES = 2 #@param {type:"integer"}
ON_JOB_ERROR = "skip" #@param ["skip", "stop"]
AUTO_DISCONNECT_WHEN_DONE = True #@param {type:"boolean"}
BACKUP_TO_DRIVE_IF_LOCAL_DOWNLOAD = True #@param {type:"boolean"}
ZIP_FRAMES_FOR_DOWNLOAD = False #@param {type:"boolean"}

#@markdown ---
#@markdown ### 4. Notifikasi & Kontrol HP Opsional (Telegram Bot / Discord)
#@markdown Kosongkan jika tidak dipakai, atau simpan token di Colab Secrets (`BRS_TELEGRAM_TOKEN`, `BRS_TELEGRAM_CHAT_ID`, `BRS_DISCORD_WEBHOOK`).
TELEGRAM_BOT_TOKEN = "" #@param {type:"string"}
TELEGRAM_CHAT_ID = "" #@param {type:"string"}
DISCORD_WEBHOOK_URL = "" #@param {type:"string"}
REPO_BRANCH = "main" #@param {type:"string"}

import os
import subprocess
import sys

REPO_URL = "https://github.com/khallure/blender-render-studio.git"
REPO_DIR = "/content/blender-render-studio"

if os.path.isdir(os.path.join(REPO_DIR, ".git")):
    subprocess.run(["git", "-C", REPO_DIR, "fetch", "origin"], check=True)
    subprocess.run(["git", "-C", REPO_DIR, "checkout", REPO_BRANCH], check=True)
    subprocess.run(["git", "-C", REPO_DIR, "pull", "--ff-only", "origin", REPO_BRANCH], check=True)
else:
    subprocess.run(["git", "clone", "--branch", REPO_BRANCH, "--depth", "1", REPO_URL, REPO_DIR], check=True)

if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from render_studio.colab_entry import run_from_colab_form

run_from_colab_form(
    input_blend=INPUT_BLEND,
    output_folder=OUTPUT_FOLDER,
    job_label=JOB_LABEL,
    multi_job_queue=MULTI_JOB_QUEUE,
    quality_preset=QUALITY_PRESET,
    camera_mode=CAMERA_MODE,
    frame_range=FRAME_RANGE,
    safety_guard=SAFETY_GUARD,
    max_crash_retries=MAX_CRASH_RETRIES,
    on_job_error=ON_JOB_ERROR,
    resolution_scale=RESOLUTION_SCALE,
    custom_samples=CUSTOM_SAMPLES,
    scene_name=SCENE_NAME,
    telegram_bot_token=TELEGRAM_BOT_TOKEN,
    telegram_chat_id=TELEGRAM_CHAT_ID,
    discord_webhook_url=DISCORD_WEBHOOK_URL,
    auto_disconnect_when_done=AUTO_DISCONNECT_WHEN_DONE,
    backup_to_drive_if_local_download=BACKUP_TO_DRIVE_IF_LOCAL_DOWNLOAD,
    zip_frames_for_download=ZIP_FRAMES_FOR_DOWNLOAD,
)
'''

    cell2_code = '''#@title 🔍 Cek Progress Folder Google Drive (Tanpa Render Ulang) { display-mode: "form" }
OUTPUT_FOLDER_TO_CHECK = "" #@param {type:"string"}
REPO_BRANCH = "main" #@param {type:"string"}

import os
import subprocess
import sys

REPO_URL = "https://github.com/khallure/blender-render-studio.git"
REPO_DIR = "/content/blender-render-studio"
if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
    subprocess.run(["git", "clone", "--branch", REPO_BRANCH, "--depth", "1", REPO_URL, REPO_DIR], check=True)
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from google.colab import auth
from render_studio.config import parse_target
from render_studio.storage import GoogleDriveStorage, make_colab_drive_service

spec = parse_target(OUTPUT_FOLDER_TO_CHECK, role="output")
if spec.kind != "gdrive_folder":
    raise ValueError("Masukkan link atau ID folder Google Drive.")

auth.authenticate_user()
svc = make_colab_drive_service()
st = GoogleDriveStorage(spec.value, make_colab_drive_service, svc=svc)
root_files = st.list_files(st.root_ref)
print("Folder:", st.describe())
print("File Root:", sorted(root_files.keys()))

frames_root = st.find_folder(st.root_ref, "01_FRAMES")
if frames_root:
    q = f"'{frames_root}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    units = svc.files().list(q=q, fields="files(id,name)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute().get("files", [])
    for u in units:
        files = st.list_files(u["id"])
        print(f" - Unit {u['name']}: {len(files)} frame tersimpan")

videos_root = st.find_folder(st.root_ref, "02_VIDEOS")
if videos_root:
    vfiles = st.list_files(videos_root)
    for name, info in sorted(vfiles.items()):
        print(f" - Video 02_VIDEOS/{name}: {info['size'] / 1048576:.2f} MB")
'''

    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"name": "Blender_Render_Studio.ipynb", "provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "cells": [
            {"cell_type": "markdown", "id": "guide-cell", "metadata": {}, "source": cell0_md},
            {
                "cell_type": "code",
                "id": "render-cell",
                "execution_count": None,
                "metadata": {"cellView": "form"},
                "outputs": [],
                "source": [ln + "\n" for ln in cell1_code.splitlines()],
            },
            {
                "cell_type": "code",
                "id": "inspect-cell",
                "execution_count": None,
                "metadata": {"cellView": "form"},
                "outputs": [],
                "source": [ln + "\n" for ln in cell2_code.splitlines()],
            },
        ],
    }


def main() -> None:
    nb = build_notebook()
    with open(NB_PATH, "w", encoding="utf-8") as fh:
        json.dump(nb, fh, indent=2, ensure_ascii=False)
    print(f"Wrote {NB_PATH}")


if __name__ == "__main__":
    main()

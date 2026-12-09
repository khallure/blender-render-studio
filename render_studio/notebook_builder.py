from __future__ import annotations

import json
from typing import Any, Dict, Optional

from . import REPO_GIT_URL


def _py_str(val: Any) -> str:
    return json.dumps("" if val is None else str(val), ensure_ascii=False)


def _py_int(val: Any, default: int = 0) -> int:
    if val in (None, ""):
        return default
    return int(val)


def _py_bool(val: Any, default: bool = True) -> str:
    if val is None:
        val = default
    return "True" if bool(val) else "False"


def build_notebook(prefill: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build Blender_Render_Studio.ipynb structure with optional prefilled form values."""
    p = dict(prefill or {})

    quick_cfg = _py_str(p.get("QUICK_CONFIG", ""))
    in_blend = _py_str(p.get("INPUT_BLEND", ""))
    out_folder = _py_str(p.get("OUTPUT_FOLDER", ""))
    job_label = _py_str(p.get("JOB_LABEL", ""))
    multi_queue = _py_str(p.get("MULTI_JOB_QUEUE", ""))

    q_preset = _py_str(p.get("QUALITY_PRESET") or "opsi_a_studio")
    cam_mode = _py_str(p.get("CAMERA_MODE") or "auto")
    f_range = _py_str(p.get("FRAME_RANGE", ""))
    res_scale = _py_int(p.get("RESOLUTION_SCALE"), 100)
    cust_samples = _py_int(p.get("CUSTOM_SAMPLES"), 0)
    scene_name = _py_str(p.get("SCENE_NAME", ""))
    safety_guard = _py_bool(p.get("SAFETY_GUARD", True), True)
    max_retries = _py_int(p.get("MAX_CRASH_RETRIES"), 2)
    on_err = _py_str(p.get("ON_JOB_ERROR") or "skip")
    auto_disc = _py_bool(p.get("AUTO_DISCONNECT_WHEN_DONE", True), True)
    bk_drive = _py_bool(p.get("BACKUP_TO_DRIVE_IF_LOCAL_DOWNLOAD", True), True)
    zip_frames = _py_bool(p.get("ZIP_FRAMES_FOR_DOWNLOAD", False), False)
    auto_desktop = _py_bool(p.get("AUTO_FROM_DESKTOP_APP", True), True)
    repo_branch = _py_str(p.get("REPO_BRANCH") or "main")

    cell0_md = [
        "# 🎬 Blender Render Studio (1-Klik Cloud GPU)\n",
        "\n",
        "Render file `.blend` Anda dengan Google Colab GPU tanpa setting ulang atau copy-paste link.\n",
        "\n",
        "### Cara Pakai Paling Simpel (Aplikasi Windows + 1-Klik Play)\n",
        "1. Di aplikasi **Blender Render Studio** (Windows), drag-drop `.blend` → pilih **Google Colab GPU** → klik **Kirim ke Drive & Buka Colab**.\n",
        "2. Di Colab, pastikan runtime memakai GPU (`Runtime` -> `Change runtime type` -> **G4**, **L4**, atau **T4**).\n",
        "3. Langsung klik tombol **Play (▶)** pada Sel 1 di bawah dan klik **Allow** saat jendela izin Drive muncul — Colab otomatis membaca antrean dari `BlenderRenderStudio_Bridge`!\n",
        "\n",
        "| GPU Colab | Kecepatan Blender Cycles | Estimasi Biaya CU | Rekomendasi |\n",
        "| :--- | :--- | :--- | :--- |\n",
        "| **G4 (Blackwell)** | Paling ngebut (~4-6x T4) | ~8.7-10 CU/jam | Project berat / butuh cepat |\n",
        "| **L4** | Cepat (~2-2.5x T4) | ~1.5-4.8 CU/jam | Seimbang cepat & hemat |\n",
        "| **T4** | Stabil | ~1.1-2.0 CU/jam | Paling hemat CU (cocok ditinggal tidur) |\n",
        "| **A100 / V100** | Boros untuk raytracing | ~10.5+ CU/jam | **Hindari** (0 RT Cores) |\n",
    ]

    cell1_code = f'''#@title 🎬 Blender Render Studio — Langsung Klik Play ▶ {{ display-mode: "form" }}
#@markdown ### 0. Mode Otomatis dari Aplikasi Windows (1-Klik Play!)
#@markdown Jika dicentang & kolom di bawah dibiarkan kosong, Colab otomatis membaca antrean dari folder `BlenderRenderStudio_Bridge` di Google Drive Anda.
AUTO_FROM_DESKTOP_APP = {auto_desktop} #@param {{type:"boolean"}}
QUICK_CONFIG = {quick_cfg} #@param {{type:"string"}}

#@markdown ---
#@markdown ### 1. Target Tunggal (atau kosongkan jika memakai QUICK_CONFIG / MULTI_JOB_QUEUE)
INPUT_BLEND = {in_blend} #@param {{type:"string"}}
OUTPUT_FOLDER = {out_folder} #@param {{type:"string"}}
JOB_LABEL = {job_label} #@param {{type:"string"}}

#@markdown ---
#@markdown ### 2. Mode Antrean Banyak File (Opsional — 1 baris = 1 project)
#@markdown Format: `Label :: Link/ID_Blend => Link/ID_Folder`
MULTI_JOB_QUEUE = {multi_queue} #@param {{type:"string"}}

#@markdown ---
#@markdown ### 3. Kualitas, Override & Perlindungan Otomatis
QUALITY_PRESET = {q_preset} #@param ["opsi_a_studio", "draft_fast", "ultra_final", "preserve_blend"]
CAMERA_MODE = {cam_mode} #@param ["auto", "active_only", "all_cameras"]
FRAME_RANGE = {f_range} #@param {{type:"string"}}
RESOLUTION_SCALE = {res_scale} #@param {{type:"integer"}}
CUSTOM_SAMPLES = {cust_samples} #@param {{type:"integer"}}
SCENE_NAME = {scene_name} #@param {{type:"string"}}
SAFETY_GUARD = {safety_guard} #@param {{type:"boolean"}}
MAX_CRASH_RETRIES = {max_retries} #@param {{type:"integer"}}
ON_JOB_ERROR = {on_err} #@param ["skip", "stop"]
AUTO_DISCONNECT_WHEN_DONE = {auto_disc} #@param {{type:"boolean"}}
BACKUP_TO_DRIVE_IF_LOCAL_DOWNLOAD = {bk_drive} #@param {{type:"boolean"}}
ZIP_FRAMES_FOR_DOWNLOAD = {zip_frames} #@param {{type:"boolean"}}

#@markdown ---
#@markdown ### 4. Notifikasi & Kontrol HP Opsional (Telegram Bot / Discord)
#@markdown Kosongkan jika tidak dipakai, atau simpan token di Colab Secrets (`BRS_TELEGRAM_TOKEN`, `BRS_TELEGRAM_CHAT_ID`, `BRS_DISCORD_WEBHOOK`).
TELEGRAM_BOT_TOKEN = "" #@param {{type:"string"}}
TELEGRAM_CHAT_ID = "" #@param {{type:"string"}}
DISCORD_WEBHOOK_URL = "" #@param {{type:"string"}}
REPO_BRANCH = {repo_branch} #@param {{type:"string"}}

import os
import subprocess
import sys

REPO_URL = {json.dumps(REPO_GIT_URL)}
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
    auto_from_desktop_app=AUTO_FROM_DESKTOP_APP,
    quick_config=QUICK_CONFIG,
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

    cell2_code = f'''#@title 🔍 Cek Progress Folder Google Drive (Tanpa Render Ulang) {{ display-mode: "form" }}
OUTPUT_FOLDER_TO_CHECK = {out_folder} #@param {{type:"string"}}
REPO_BRANCH = {repo_branch} #@param {{type:"string"}}

import os
import subprocess
import sys

REPO_URL = {json.dumps(REPO_GIT_URL)}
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
    q = f"'{{frames_root}}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    units = svc.files().list(q=q, fields="files(id,name)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute().get("files", [])
    for u in units:
        files = st.list_files(u["id"])
        print(f" - Unit {{u['name']}}: {{len(files)}} frame tersimpan")

videos_root = st.find_folder(st.root_ref, "02_VIDEOS")
if videos_root:
    vfiles = st.list_files(videos_root)
    for name, info in sorted(vfiles.items()):
        print(f" - Video 02_VIDEOS/{{name}}: {{info['size'] / 1048576:.2f}} MB")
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

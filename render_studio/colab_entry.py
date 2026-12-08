from __future__ import annotations

import os
import shutil
import subprocess
import time
import zipfile
from dataclasses import replace
from typing import Any, Dict, List, Optional

from .config import GuardConfig, JobSpec, TargetSpec, parse_frame_range, parse_queue_text, parse_target, sanitize_label
from .engine import CancelledByUser, run_queue
from .environment import detect_gpu, is_colab
from .storage import ensure_colab_backup_folder, make_colab_drive_service


def _install_colab_apt_deps() -> None:
    subprocess.run(
        [
            "apt-get",
            "-qq",
            "update",
        ],
        check=True,
    )
    subprocess.run(
        [
            "apt-get",
            "-qq",
            "install",
            "-y",
            "libxi6",
            "libxxf86vm1",
            "libxfixes3",
            "libxrender1",
            "libgl1",
            "libxkbcommon0",
            "libsm6",
            "libxext6",
            "libgomp1",
            "zstd",
            "ffmpeg",
        ],
        check=True,
    )


def _zip_folder_or_videos(local_dir: str, zip_path: str, include_frames: bool) -> str:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(local_dir):
            rel_root = os.path.relpath(root, local_dir)
            if (not include_frames) and rel_root.startswith("01_FRAMES"):
                continue
            for fn in files:
                full = os.path.join(root, fn)
                arc = os.path.join(rel_root, fn) if rel_root != "." else fn
                zf.write(full, arcname=arc)
    return zip_path


def run_from_colab_form(
    input_blend: str = "",
    output_folder: str = "",
    job_label: str = "",
    multi_job_queue: str = "",
    quality_preset: str = "opsi_a_studio",
    camera_mode: str = "auto",
    frame_range: str = "",
    safety_guard: bool = True,
    auto_disconnect_when_done: bool = True,
    backup_to_drive_if_local_download: bool = True,
    zip_frames_for_download: bool = False,
) -> List[Dict[str, Any]]:
    """Entrypoint called from Blender_Render_Studio.ipynb Colab Form cell."""
    if not is_colab():
        raise RuntimeError("run_from_colab_form() hanya berjalan di dalam Google Colab.")

    gpu = detect_gpu()
    print(f"GPU_DETECTED={gpu['gpu_name']} ({gpu['memory_total']}) | driver={gpu['driver_version']} | tier={gpu['tier']}", flush=True)
    if not gpu["has_gpu"]:
        raise RuntimeError(
            "Runtime Colab ini tidak memakai GPU (sedang CPU/TPU). "
            "Buka menu Runtime -> Change runtime type -> pilih T4, L4, atau G4 GPU."
        )
    if gpu.get("warning"):
        print(f"PERINGATAN_GPU: {gpu['warning']}", flush=True)

    guard = GuardConfig(enabled=bool(safety_guard))
    if (multi_job_queue or "").strip():
        jobs = parse_queue_text(
            multi_job_queue,
            preset=quality_preset,
            camera_mode=camera_mode,
            frame_range=frame_range,
            guard=guard,
            backup_to_drive_if_local_download=backup_to_drive_if_local_download,
            zip_frames_for_download=zip_frames_for_download,
        )
    else:
        if not (input_blend or "").strip() or not (output_folder or "").strip():
            raise ValueError(
                "Isi INPUT_BLEND dan OUTPUT_FOLDER (atau isi MULTI_JOB_QUEUE untuk antrean batch)."
            )
        in_spec = parse_target(input_blend, role="input")
        out_spec = parse_target(output_folder, role="output")
        f_start, f_end = parse_frame_range(frame_range)
        lbl = sanitize_label(job_label) if (job_label or "").strip() else sanitize_label(
            os.path.splitext(os.path.basename(in_spec.value))[0] if in_spec.kind == "local" else "RenderJob"
        )
        jobs = [
            JobSpec(
                tag="P1",
                label=lbl,
                input_spec=in_spec,
                output_spec=out_spec,
                preset=quality_preset,
                camera_mode=camera_mode,
                frame_start=f_start,
                frame_end=f_end,
                guard=guard,
                backup_to_drive_if_local_download=backup_to_drive_if_local_download,
                zip_frames_for_download=zip_frames_for_download,
            )
        ]

    _install_colab_apt_deps()

    need_drive = any(
        j.input_spec.is_drive()
        or j.output_spec.is_drive()
        or (j.output_spec.kind == "colab_download" and j.backup_to_drive_if_local_download)
        for j in jobs
    )
    svc = None
    if need_drive:
        from google.colab import auth

        auth.authenticate_user()
        svc = make_colab_drive_service()

    from google.colab import files as colab_files

    prepared_jobs: List[JobSpec] = []
    download_jobs: List[tuple[JobSpec, str, Optional[str]]] = []

    for j in jobs:
        cur = j
        if cur.input_spec.kind == "colab_upload":
            print(f"\n[{cur.tag}] Silakan pilih file .blend dari komputer Anda...", flush=True)
            uploaded = colab_files.upload()
            if not uploaded:
                raise RuntimeError(f"[{cur.tag}] Upload file .blend dibatalkan.")
            up_dir = "/content/local_uploads"
            os.makedirs(up_dir, exist_ok=True)
            first_name = next(iter(uploaded.keys()))
            up_path = os.path.join(up_dir, os.path.basename(first_name))
            with open(up_path, "wb") as fh:
                fh.write(uploaded[first_name])
            lbl = sanitize_label(os.path.splitext(first_name)[0], cur.label) if cur.label.startswith("UploadJob_") else cur.label
            cur = replace(cur, label=lbl, input_spec=TargetSpec("local", up_path, first_name))

        if cur.output_spec.kind in ("colab_download", "colab_drive_and_download"):
            out_local = os.path.join("/content/local_outputs", f"{cur.tag}_{cur.label}")
            os.makedirs(out_local, exist_ok=True)
            backup_id: Optional[str] = None
            if (cur.output_spec.kind == "colab_drive_and_download" or cur.backup_to_drive_if_local_download) and svc is not None:
                stamp = time.strftime("%Y%m%d_%H%M%S")
                backup_id = ensure_colab_backup_folder(svc, f"{cur.label}_{stamp}")
                print(
                    f"[{cur.tag}] Auto-backup Drive aktif: https://drive.google.com/drive/folders/{backup_id}",
                    flush=True,
                )
            cur = replace(cur, output_spec=TargetSpec("local", out_local, cur.output_spec.raw))
            download_jobs.append((cur, out_local, backup_id))

        prepared_jobs.append(cur)

    results: List[Dict[str, Any]] = []
    was_interrupted = False
    has_unbacked_local_download = any(b_id is None for _, _, b_id in download_jobs)

    try:
        results = run_queue(prepared_jobs, backend="colab", work_dir="/content", colab_svc=svc)

        for dj, local_dir, backup_id in download_jobs:
            if backup_id and svc is not None:
                from .storage import GoogleDriveStorage

                dst = GoogleDriveStorage(backup_id, make_colab_drive_service, svc=svc, upload_pacing_sec=1.0)
                print(f"[{dj.tag}] Mengunggah salinan hasil ke Google Drive Backup...", flush=True)
                for root, _, fns in os.walk(local_dir):
                    rel = os.path.relpath(root, local_dir)
                    target_fid = dst.root_ref
                    if rel != ".":
                        for part in rel.replace("\\", "/").split("/"):
                            target_fid = dst.ensure_folder(target_fid, part)
                    for fn in fns:
                        dst.upload_file(target_fid, fn, os.path.join(root, fn), None, "application/octet-stream", True)

            zip_path = os.path.join("/content", f"{dj.tag}_{dj.label}_OUTPUT.zip")
            _zip_folder_or_videos(local_dir, zip_path, include_frames=dj.zip_frames_for_download)
            print(f"[{dj.tag}] Memicu download ke PC lokal: {os.path.basename(zip_path)}...", flush=True)
            colab_files.download(zip_path)
            shutil.rmtree(local_dir, ignore_errors=True)
    except (KeyboardInterrupt, CancelledByUser):
        was_interrupted = True
        raise
    finally:
        if auto_disconnect_when_done and not was_interrupted:
            if has_unbacked_local_download:
                print(
                    "INFO: Auto-disconnect dilewati karena output memakai DOWNLOAD_LOKAL tanpa backup Drive. "
                    "Putuskan runtime manual setelah file ZIP selesai terdownload.",
                    flush=True,
                )
            else:
                print("ALL_DONE_UNASSIGNING=OK (menunggu 15 detik sebelum mematikan runtime...)", flush=True)
                time.sleep(15)
                from google.colab import runtime

                runtime.unassign()
    return results

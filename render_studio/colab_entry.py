from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import zipfile
from dataclasses import replace
from typing import Any, Dict, List, Optional

from .config import (
    GuardConfig,
    JobSpec,
    TargetSpec,
    decode_quick_config,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, run_queue
from .environment import detect_gpu, is_colab
from .notifier import NotifierConfig, RemoteNotifier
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


def _colab_secret(name: str) -> str:
    try:
        from google.colab import userdata

        return str(userdata.get(name) or "").strip()
    except Exception:
        return ""


def _apply_quick_config(params: Dict[str, Any], quick_config: str) -> Dict[str, Any]:
    """Merge optional BRS1: quick-config token onto Colab form parameters."""
    merged = dict(params)
    token = (quick_config or "").strip()
    if not token:
        return merged
    decoded = decode_quick_config(token)
    for key, val in decoded.items():
        if key in ("input_blend", "output_folder", "multi_job_queue"):
            if val not in (None, ""):
                merged[key] = val
        elif val is not None:
            merged[key] = val
    print("[QUICK_CONFIG] Setting berhasil dimuat dari kode cepat.", flush=True)
    return merged


def run_from_colab_form(
    input_blend: str = "",
    output_folder: str = "",
    job_label: str = "",
    multi_job_queue: str = "",
    quality_preset: str = "opsi_a_studio",
    camera_mode: str = "auto",
    frame_range: str = "",
    safety_guard: bool = True,
    max_crash_retries: int = 2,
    on_job_error: str = "skip",
    resolution_scale: int = 100,
    custom_samples: int = 0,
    scene_name: str = "",
    telegram_bot_token: str = "",
    telegram_chat_id: str = "",
    discord_webhook_url: str = "",
    auto_disconnect_when_done: bool = True,
    backup_to_drive_if_local_download: bool = True,
    zip_frames_for_download: bool = False,
    quick_config: str = "",
) -> List[Dict[str, Any]]:
    """Entrypoint called from Blender_Render_Studio.ipynb Colab Form cell."""
    if not is_colab():
        raise RuntimeError("run_from_colab_form() hanya berjalan di dalam Google Colab.")

    merged = _apply_quick_config(
        {
            "input_blend": input_blend,
            "output_folder": output_folder,
            "job_label": job_label,
            "multi_job_queue": multi_job_queue,
            "quality_preset": quality_preset,
            "camera_mode": camera_mode,
            "frame_range": frame_range,
            "safety_guard": safety_guard,
            "max_crash_retries": max_crash_retries,
            "on_job_error": on_job_error,
            "resolution_scale": resolution_scale,
            "custom_samples": custom_samples,
            "scene_name": scene_name,
        },
        quick_config,
    )
    input_blend = str(merged.get("input_blend") or "")
    output_folder = str(merged.get("output_folder") or "")
    job_label = str(merged.get("job_label") or "")
    multi_job_queue = str(merged.get("multi_job_queue") or "")
    quality_preset = str(merged.get("quality_preset") or "opsi_a_studio")
    camera_mode = str(merged.get("camera_mode") or "auto")
    frame_range = str(merged.get("frame_range") or "")
    safety_guard = bool(merged.get("safety_guard", True))
    max_crash_retries = int(merged.get("max_crash_retries", 2))
    on_job_error = str(merged.get("on_job_error") or "skip")
    resolution_scale = int(merged.get("resolution_scale", 100))
    custom_samples = int(merged.get("custom_samples", 0))
    scene_name = str(merged.get("scene_name") or "")

    gpu = detect_gpu()
    print(f"GPU_DETECTED={gpu['gpu_name']} ({gpu['memory_total']}) | driver={gpu['driver_version']} | tier={gpu['tier']}", flush=True)
    if not gpu["has_gpu"]:
        raise RuntimeError(
            "Runtime Colab ini tidak memakai GPU (sedang CPU/TPU). "
            "Buka menu Runtime -> Change runtime type -> pilih T4, L4, atau G4 GPU."
        )
    if gpu.get("warning"):
        print(f"PERINGATAN_GPU: {gpu['warning']}", flush=True)

    guard = GuardConfig(
        enabled=bool(safety_guard),
        max_crash_retries=max(0, int(max_crash_retries)),
        on_job_error=on_job_error or "skip",
    )
    res_ov = int(resolution_scale) if resolution_scale not in (None, 0, 100) else None
    samp_ov = int(custom_samples) if custom_samples and int(custom_samples) > 0 else None
    sc_name = (scene_name or "").strip()

    if (multi_job_queue or "").strip():
        jobs = parse_queue_text(
            multi_job_queue,
            preset=quality_preset,
            camera_mode=camera_mode,
            frame_range=frame_range,
            guard=guard,
            backup_to_drive_if_local_download=backup_to_drive_if_local_download,
            zip_frames_for_download=zip_frames_for_download,
            resolution_scale=res_ov,
            custom_samples=samp_ov,
            scene_name=sc_name,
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
                resolution_scale=res_ov,
                custom_samples=samp_ov,
                scene_name=sc_name,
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

    cancel_ev = threading.Event()
    pause_ev = threading.Event()
    preview_file = "/content/latest_preview.png"
    live_stat: Dict[str, Any] = {"job": "", "done": 0, "total": 0, "eta": 0.0, "preview": ""}

    def _on_ev(ev: Dict[str, Any]) -> None:
        k = ev.get("type", "")
        if k == "start":
            live_stat["job"] = f"{ev.get('job_tag', '')} {ev.get('job_label', '')}".strip()
        elif k == "unit_start":
            live_stat["done"] = ev.get("existing", 0)
            live_stat["total"] = ev.get("total", 0)
        elif k == "progress":
            live_stat["done"] = ev.get("done", live_stat["done"])
            live_stat["total"] = ev.get("total", live_stat["total"])
            live_stat["eta"] = ev.get("eta_min", 0.0)
        if ev.get("preview_path"):
            live_stat["preview"] = str(ev["preview_path"])

    tg_tok = (telegram_bot_token or "").strip() or os.environ.get("BRS_TELEGRAM_TOKEN", "") or _colab_secret("BRS_TELEGRAM_TOKEN")
    tg_cid = (telegram_chat_id or "").strip() or os.environ.get("BRS_TELEGRAM_CHAT_ID", "") or _colab_secret("BRS_TELEGRAM_CHAT_ID")
    dc_hook = (discord_webhook_url or "").strip() or os.environ.get("BRS_DISCORD_WEBHOOK", "") or _colab_secret("BRS_DISCORD_WEBHOOK")
    n_cfg = NotifierConfig(telegram_token=tg_tok, telegram_chat_id=tg_cid, discord_webhook=dc_hook)
    notifier = RemoteNotifier(
        n_cfg,
        status_provider=lambda: (
            f"🖥️ Colab GPU: {gpu['gpu_name']}\n"
            f"📦 Job: {live_stat['job'] or '-'} | State: {'PAUSED' if pause_ev.is_set() else 'RUNNING'}\n"
            f"🎞️ Progress: {live_stat['done']}/{live_stat['total']} frame | ETA {live_stat['eta']:.1f} menit"
        ),
        preview_provider=lambda: live_stat["preview"] if (live_stat["preview"] and os.path.isfile(live_stat["preview"])) else preview_file,
        on_pause=pause_ev.set,
        on_resume=pause_ev.clear,
        on_stop=cancel_ev.set,
    )
    if n_cfg.telegram_enabled():
        notifier.start_bot_polling()

    try:
        results = run_queue(
            prepared_jobs,
            backend="colab",
            work_dir="/content",
            cancel_event=cancel_ev,
            pause_event=pause_ev,
            event_cb=_on_ev,
            colab_svc=svc,
            notifier=notifier,
            preview_out_path=preview_file,
            on_job_error=on_job_error or "skip",
        )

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
        notifier.send_message("⏹️ Render di Colab dihentikan.")
        raise
    finally:
        notifier.stop_bot_polling()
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

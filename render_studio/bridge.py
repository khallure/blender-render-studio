from __future__ import annotations

import json
import os
import platform
import shutil
import time
from typing import Any, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL
from .config import JobSpec, parse_frame_range, sanitize_label
from .storage import md5_file


BRIDGE_FOLDER_NAME = "BlenderRenderStudio_Bridge"
ACTIVE_QUEUE_FILENAME = "ACTIVE_QUEUE.json"
_SETTINGS_FILENAME = "desktop_settings.json"


def _settings_path(state_dir: Optional[str] = None) -> str:
    root = os.path.abspath(os.path.expanduser(state_dir or "~/.blender-render-studio"))
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, _SETTINGS_FILENAME)


def load_desktop_settings(state_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load persisted desktop/bridge preferences safely."""
    default: Dict[str, Any] = {
        "bridge_root": "",
        "auto_mirror_to_local": True,
        "mirror_frames": False,
    }
    path = _settings_path(state_dir)
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            return {
                "bridge_root": str(raw.get("bridge_root") or ""),
                "auto_mirror_to_local": bool(raw.get("auto_mirror_to_local", True)),
                "mirror_frames": bool(raw.get("mirror_frames", False)),
            }
    except Exception:
        pass
    return default


def save_desktop_settings(data: Dict[str, Any], state_dir: Optional[str] = None) -> Dict[str, Any]:
    """Persist desktop/bridge preferences atomically."""
    cur = load_desktop_settings(state_dir=state_dir)
    if "bridge_root" in data:
        cur["bridge_root"] = str(data.get("bridge_root") or "").strip()
    if "auto_mirror_to_local" in data:
        cur["auto_mirror_to_local"] = bool(data.get("auto_mirror_to_local"))
    if "mirror_frames" in data:
        cur["mirror_frames"] = bool(data.get("mirror_frames"))
    path = _settings_path(state_dir)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return cur


def detect_drive_roots() -> List[Dict[str, Any]]:
    """Detect Google Drive Desktop sync roots across Windows, macOS, and Linux."""
    roots: List[Dict[str, Any]] = []
    seen = set()
    sys_name = platform.system()

    if sys_name == "Windows":
        for code in range(ord("D"), ord("Z") + 1):
            letter = chr(code)
            for sub in ("My Drive", "Drive Saya"):
                cand = f"{letter}:\\{sub}"
                if os.path.isdir(cand):
                    norm = os.path.abspath(cand)
                    if norm.lower() in seen:
                        continue
                    seen.add(norm.lower())
                    bpath = os.path.join(norm, BRIDGE_FOLDER_NAME)
                    roots.append(
                        {
                            "drive": f"{letter}:",
                            "path": norm,
                            "bridge_path": bpath,
                            "bridge_exists": os.path.isdir(bpath),
                        }
                    )
    else:
        candidates: List[str] = []
        cloud_dir = os.path.expanduser("~/Library/CloudStorage")
        if os.path.isdir(cloud_dir):
            for entry in os.scandir(cloud_dir):
                if entry.is_dir() and entry.name.startswith("GoogleDrive"):
                    for sub in ("My Drive", "Drive Saya"):
                        p = os.path.join(entry.path, sub)
                        if os.path.isdir(p):
                            candidates.append(p)
        for p in (os.path.expanduser("~/Google Drive"), os.path.expanduser("~/My Drive")):
            if os.path.isdir(p):
                candidates.append(p)
        for cand in candidates:
            norm = os.path.abspath(cand)
            if norm in seen:
                continue
            seen.add(norm)
            bpath = os.path.join(norm, BRIDGE_FOLDER_NAME)
            roots.append(
                {
                    "drive": os.path.basename(os.path.dirname(norm)) or norm,
                    "path": norm,
                    "bridge_path": bpath,
                    "bridge_exists": os.path.isdir(bpath),
                }
            )
    return roots


def ensure_bridge_folder(root_or_bridge: str) -> str:
    """Create and return the canonical BlenderRenderStudio_Bridge directory."""
    raw = (root_or_bridge or "").strip()
    if not raw:
        raise ValueError("Path folder Google Drive Bridge tidak boleh kosong.")
    norm = os.path.abspath(os.path.expanduser(raw))
    if os.path.basename(norm).lower() == BRIDGE_FOLDER_NAME.lower():
        bridge_dir = norm
    else:
        bridge_dir = os.path.join(norm, BRIDGE_FOLDER_NAME)
    os.makedirs(bridge_dir, exist_ok=True)
    os.makedirs(os.path.join(bridge_dir, "Jobs"), exist_ok=True)
    return bridge_dir


def _atomic_copy_file(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    tmp = dst + ".part"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _is_subpath(child_abs: str, parent_abs: str) -> bool:
    try:
        return os.path.commonpath([child_abs, parent_abs]) == parent_abs
    except ValueError:
        return False


def stage_jobs_for_colab_bridge(jobs: List[JobSpec], bridge_dir: str) -> Dict[str, Any]:
    """Copy local .blend files into Drive Bridge and write ACTIVE_QUEUE.json atomically."""
    bridge_abs = ensure_bridge_folder(bridge_dir)
    active_jobs = [j for j in jobs if j.enabled]
    if not active_jobs:
        raise ValueError("Tidak ada job aktif untuk dikirim ke Colab Bridge.")

    staged_jobs: List[Dict[str, Any]] = []
    used_labels: set[str] = set()

    for idx, job in enumerate(active_jobs, start=1):
        safe_lbl = sanitize_label(job.label, f"Job_{idx}")
        if safe_lbl in used_labels:
            safe_lbl = f"{safe_lbl}_{idx}"
        used_labels.add(safe_lbl)

        job_root = os.path.join(bridge_abs, "Jobs", safe_lbl)
        in_dir = os.path.join(job_root, "input")
        out_dir = os.path.join(job_root, "output")
        os.makedirs(in_dir, exist_ok=True)
        os.makedirs(out_dir, exist_ok=True)

        input_rel_path = ""
        input_drive_id = ""
        input_size_bytes = 0
        input_md5 = ""

        if job.input_spec.kind == "local":
            src = os.path.abspath(job.input_spec.value)
            if not os.path.isfile(src):
                raise FileNotFoundError(f"[{job.tag}] File .blend lokal tidak ditemukan: {src}")
            base = os.path.basename(src)
            dst = os.path.join(in_dir, base)
            src_size = os.path.getsize(src)
            src_md5 = md5_file(src)
            need_copy = True
            if os.path.isfile(dst) and os.path.getsize(dst) == src_size:
                if md5_file(dst) == src_md5:
                    need_copy = False
            if need_copy:
                _atomic_copy_file(src, dst)
            input_rel_path = f"Jobs/{safe_lbl}/input/{base}"
            input_size_bytes = src_size
            input_md5 = src_md5
        elif job.input_spec.kind == "gdrive_file":
            input_drive_id = job.input_spec.value
        else:
            raise ValueError(
                f"[{job.tag}] Input jenis '{job.input_spec.kind}' tidak didukung di Drive Bridge. "
                "Pilih file .blend lokal atau link Google Drive."
            )

        output_rel_path = ""
        output_drive_id = ""
        local_mirror_dir = ""
        if job.output_spec.kind == "gdrive_folder":
            output_drive_id = job.output_spec.value
        else:
            output_rel_path = f"Jobs/{safe_lbl}/output"
            if job.output_spec.kind == "local":
                out_abs = os.path.abspath(job.output_spec.value)
                if not _is_subpath(out_abs, bridge_abs):
                    local_mirror_dir = out_abs

        frame_range = ""
        if job.frame_start is not None and job.frame_end is not None:
            frame_range = str(job.frame_start) if job.frame_start == job.frame_end else f"{job.frame_start}..{job.frame_end}"

        staged_jobs.append(
            {
                "tag": job.tag or f"P{idx}",
                "label": safe_lbl,
                "input_rel_path": input_rel_path,
                "input_drive_id": input_drive_id,
                "input_size_bytes": input_size_bytes,
                "input_md5": input_md5,
                "output_rel_path": output_rel_path,
                "output_drive_id": output_drive_id,
                "local_mirror_dir": local_mirror_dir,
                "preset": job.preset,
                "camera_mode": job.camera_mode,
                "frame_range": frame_range,
                "resolution_scale": int(job.resolution_scale) if job.resolution_scale else 100,
                "custom_samples": int(job.custom_samples) if job.custom_samples else 0,
                "scene_name": job.scene_name or "",
                "safety_guard": bool(job.guard.enabled),
                "max_crash_retries": int(job.guard.max_crash_retries),
                "on_job_error": job.guard.on_job_error,
            }
        )

    manifest = {
        "version": 1,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "bridge_dir": bridge_abs,
        "jobs": staged_jobs,
    }
    manifest_path = os.path.join(bridge_abs, ACTIVE_QUEUE_FILENAME)
    tmp_manifest = os.path.join(bridge_abs, f".tmp_{ACTIVE_QUEUE_FILENAME}")
    with open(tmp_manifest, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    os.replace(tmp_manifest, manifest_path)

    return {
        "ok": True,
        "bridge_dir": bridge_abs,
        "manifest_path": manifest_path,
        "colab_url": COLAB_NOTEBOOK_URL,
        "staged_count": len(staged_jobs),
        "jobs": staged_jobs,
    }


def _copy_if_newer_or_diff(src: str, dst: str) -> bool:
    src_size = os.path.getsize(src)
    if os.path.isfile(dst) and os.path.getsize(dst) == src_size:
        return False
    _atomic_copy_file(src, dst)
    return True


def scan_bridge_output_progress(
    bridge_dir: str,
    auto_mirror: bool = True,
    mirror_frames: bool = False,
) -> Dict[str, Any]:
    """Inspect synced Colab outputs in Drive Bridge and auto-mirror completed videos to PC folders."""
    bridge_abs = os.path.abspath(os.path.expanduser(bridge_dir))
    manifest_path = os.path.join(bridge_abs, ACTIVE_QUEUE_FILENAME)
    if not os.path.isfile(manifest_path):
        return {
            "has_active_queue": False,
            "created_at": "",
            "jobs": [],
            "total_frames_synced": 0,
            "total_frames_expected": 0,
            "latest_preview_path": "",
            "all_videos_ready": False,
        }

    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)

    job_reports: List[Dict[str, Any]] = []
    total_synced = 0
    total_expected = 0
    best_preview = ""
    best_preview_mtime = -1.0

    for j in manifest.get("jobs", []):
        out_rel = str(j.get("output_rel_path") or "").strip()
        expected_frames = 0
        frames_synced = 0
        videos_synced: List[str] = []
        mirrored_videos: List[str] = []
        job_preview = ""

        if out_rel:
            out_dir = os.path.join(bridge_abs, *out_rel.replace("\\", "/").split("/"))
            audit_path = os.path.join(out_dir, "00_SCENE_AUDIT.json")
            fr_str = str(j.get("frame_range") or "").strip()
            if fr_str:
                try:
                    fs, fe = parse_frame_range(fr_str)
                    if fs is not None and fe is not None:
                        expected_frames = max(0, int(fe) - int(fs) + 1)
                except Exception:
                    pass
            if expected_frames == 0 and os.path.isfile(audit_path):
                try:
                    with open(audit_path, "r", encoding="utf-8") as afh:
                        audit = json.load(afh)
                    fs = int(audit.get("frame_start", 1))
                    fe = int(audit.get("frame_end", 0))
                    expected_frames = max(0, fe - fs + 1)
                except Exception:
                    pass

            frames_dir = os.path.join(out_dir, "01_FRAMES")
            if os.path.isdir(frames_dir):
                job_prev_mtime = -1.0
                for rdir, _, fns in os.walk(frames_dir):
                    for fn in fns:
                        low = fn.lower()
                        if low.endswith((".png", ".exr")):
                            frames_synced += 1
                            full = os.path.join(rdir, fn)
                            if low.endswith(".png"):
                                try:
                                    mt = os.path.getmtime(full)
                                    if mt > job_prev_mtime:
                                        job_prev_mtime = mt
                                        job_preview = full
                                    if mt > best_preview_mtime:
                                        best_preview_mtime = mt
                                        best_preview = full
                                except OSError:
                                    pass

            videos_dir = os.path.join(out_dir, "02_VIDEOS")
            if os.path.isdir(videos_dir):
                for entry in sorted(os.scandir(videos_dir), key=lambda e: e.name.lower()):
                    if entry.is_file() and entry.name.lower().endswith(".mp4"):
                        videos_synced.append(entry.path)

            mirror_dir = str(j.get("local_mirror_dir") or "").strip()
            if auto_mirror and mirror_dir and (videos_synced or (mirror_frames and frames_synced > 0)):
                os.makedirs(mirror_dir, exist_ok=True)
                for vp in videos_synced:
                    dst = os.path.join(mirror_dir, os.path.basename(vp))
                    _copy_if_newer_or_diff(vp, dst)
                    mirrored_videos.append(dst)
                if mirror_frames and os.path.isdir(frames_dir):
                    for rdir, _, fns in os.walk(frames_dir):
                        rel_f = os.path.relpath(rdir, out_dir)
                        for fn in fns:
                            if fn.lower().endswith((".png", ".exr")):
                                _copy_if_newer_or_diff(os.path.join(rdir, fn), os.path.join(mirror_dir, rel_f, fn))

        total_synced += frames_synced
        total_expected += expected_frames
        job_reports.append(
            {
                "tag": j.get("tag", "P1"),
                "label": j.get("label", "RenderJob"),
                "frames_synced": frames_synced,
                "frames_expected": expected_frames,
                "videos_synced": [os.path.basename(v) for v in videos_synced],
                "mirrored_videos": mirrored_videos,
                "local_mirror_dir": j.get("local_mirror_dir", ""),
                "latest_preview_path": job_preview,
            }
        )

    return {
        "has_active_queue": True,
        "created_at": str(manifest.get("created_at") or ""),
        "jobs": job_reports,
        "total_frames_synced": total_synced,
        "total_frames_expected": total_expected,
        "latest_preview_path": best_preview,
        "all_videos_ready": bool(job_reports) and all(len(r["videos_synced"]) > 0 for r in job_reports),
    }

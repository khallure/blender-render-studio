from __future__ import annotations

import json
import os
import platform
import shutil
import time
from typing import Any, Dict, List, Optional, Tuple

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


def _default_settings() -> Dict[str, Any]:
    return {
        "bridge_root": "",
        "auto_mirror_to_local": True,
        "mirror_frames": False,
        "theme": "light",
        "execution_mode": "local",
        "default_blender_bin": "",
        "custom_blenders": [],
        "global_python_script": "",
        "sound_alerts": True,
        "notification_window": True,
        "post_action": "none",
        "lan_enabled": False,
        "lan_port": 8766,
        "lan_read_only": False,
        "last_queue_name": "New Queue",
        "window_geometry": {"width": 1180, "height": 680, "x": None, "y": None},
    }


def load_desktop_settings(state_dir: Optional[str] = None) -> Dict[str, Any]:
    """Load persisted desktop/bridge/UI preferences safely."""
    default = _default_settings()
    path = _settings_path(state_dir)
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            geom = raw.get("window_geometry")
            clean_geom = dict(default["window_geometry"])
            if isinstance(geom, dict):
                clean_geom["width"] = max(820, int(geom.get("width") or 1180))
                clean_geom["height"] = max(540, int(geom.get("height") or 680))
                clean_geom["x"] = int(geom["x"]) if geom.get("x") is not None else None
                clean_geom["y"] = int(geom["y"]) if geom.get("y") is not None else None
            custom_bl = raw.get("custom_blenders")
            clean_custom = [str(p).strip() for p in custom_bl if str(p or "").strip()] if isinstance(custom_bl, list) else []
            theme = str(raw.get("theme") or "light").lower()
            ex_mode = str(raw.get("execution_mode") or "local").lower()
            post_act = str(raw.get("post_action") or "none").lower()
            return {
                "bridge_root": str(raw.get("bridge_root") or ""),
                "auto_mirror_to_local": bool(raw.get("auto_mirror_to_local", True)),
                "mirror_frames": bool(raw.get("mirror_frames", False)),
                "theme": theme if theme in ("dark", "light") else "light",
                "execution_mode": ex_mode if ex_mode in ("local", "colab") else "local",
                "default_blender_bin": str(raw.get("default_blender_bin") or ""),
                "custom_blenders": clean_custom,
                "global_python_script": str(raw.get("global_python_script") or ""),
                "sound_alerts": bool(raw.get("sound_alerts", True)),
                "notification_window": bool(raw.get("notification_window", True)),
                "post_action": post_act if post_act in ("none", "sleep", "hibernate", "shutdown") else "none",
                "lan_enabled": bool(raw.get("lan_enabled", False)),
                "lan_port": int(raw.get("lan_port") or 8766),
                "lan_read_only": bool(raw.get("lan_read_only", False)),
                "last_queue_name": str(raw.get("last_queue_name") or "New Queue"),
                "window_geometry": clean_geom,
            }
    except Exception:
        pass
    return default


def save_desktop_settings(data: Dict[str, Any], state_dir: Optional[str] = None) -> Dict[str, Any]:
    """Persist desktop/bridge/UI preferences atomically."""
    cur = load_desktop_settings(state_dir=state_dir)
    if "bridge_root" in data:
        cur["bridge_root"] = str(data.get("bridge_root") or "").strip()
    if "auto_mirror_to_local" in data:
        cur["auto_mirror_to_local"] = bool(data.get("auto_mirror_to_local"))
    if "mirror_frames" in data:
        cur["mirror_frames"] = bool(data.get("mirror_frames"))
    if "theme" in data and str(data["theme"]).lower() in ("dark", "light"):
        cur["theme"] = str(data["theme"]).lower()
    if "execution_mode" in data and str(data["execution_mode"]).lower() in ("local", "colab"):
        cur["execution_mode"] = str(data["execution_mode"]).lower()
    if "default_blender_bin" in data:
        cur["default_blender_bin"] = str(data.get("default_blender_bin") or "").strip()
    if "custom_blenders" in data and isinstance(data["custom_blenders"], list):
        cur["custom_blenders"] = [str(x).strip() for x in data["custom_blenders"] if str(x or "").strip()]
    if "global_python_script" in data:
        cur["global_python_script"] = str(data.get("global_python_script") or "").strip()
    if "sound_alerts" in data:
        cur["sound_alerts"] = bool(data.get("sound_alerts"))
    if "notification_window" in data:
        cur["notification_window"] = bool(data.get("notification_window"))
    if "post_action" in data and str(data["post_action"]).lower() in ("none", "sleep", "hibernate", "shutdown"):
        cur["post_action"] = str(data["post_action"]).lower()
    if "lan_enabled" in data:
        cur["lan_enabled"] = bool(data.get("lan_enabled"))
    if "lan_port" in data and data.get("lan_port") not in (None, ""):
        cur["lan_port"] = max(1024, min(65535, int(data["lan_port"])))
    if "lan_read_only" in data:
        cur["lan_read_only"] = bool(data.get("lan_read_only"))
    if "last_queue_name" in data:
        cur["last_queue_name"] = str(data.get("last_queue_name") or "New Queue").strip() or "New Queue"
    if "window_geometry" in data and isinstance(data["window_geometry"], dict):
        g = data["window_geometry"]
        cur["window_geometry"] = {
            "width": max(820, int(g.get("width") or 1180)),
            "height": max(540, int(g.get("height") or 680)),
            "x": int(g["x"]) if g.get("x") is not None else None,
            "y": int(g["y"]) if g.get("y") is not None else None,
        }
    path = _settings_path(state_dir)
    _write_json_atomic(path, cur)
    return cur


def _write_json_atomic(path: str, payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), f".tmp_{os.getpid()}_{os.path.basename(path)}")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json_safe(path: str) -> Dict[str, Any]:
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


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
        raise ValueError("Google Drive Bridge folder path cannot be empty.")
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


def _move_file_safe(src: str, dst: str) -> bool:
    """Move a non-empty file atomically (same-volume rename or verified cross-device move)."""
    if not os.path.isfile(src):
        return False
    try:
        src_size = os.path.getsize(src)
        if src_size <= 0:
            return False
        os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
        try:
            os.replace(src, dst)
            return True
        except OSError:
            part = dst + ".part"
            try:
                shutil.copy2(src, part)
                os.replace(part, dst)
                if os.path.isfile(dst) and os.path.getsize(dst) == src_size:
                    os.remove(src)
                    return True
                return False
            finally:
                if os.path.isfile(part):
                    try:
                        os.remove(part)
                    except OSError:
                        pass
    except OSError:
        return False


def _move_dir_contents(src_dir: str, dst_dir: str) -> bool:
    """Move all non-empty files from src_dir into dst_dir, preserving relative subdirectories."""
    if not os.path.isdir(src_dir):
        return True
    os.makedirs(dst_dir, exist_ok=True)
    all_ok = True
    for rdir, _, fns in os.walk(src_dir):
        rel = os.path.relpath(rdir, src_dir)
        for fn in fns:
            src_fp = os.path.join(rdir, fn)
            dst_fp = os.path.join(dst_dir, fn) if rel == "." else os.path.join(dst_dir, rel, fn)
            if not _move_file_safe(src_fp, dst_fp):
                all_ok = False
    return all_ok


def _is_subpath(child_abs: str, parent_abs: str) -> bool:
    try:
        return os.path.commonpath([child_abs, parent_abs]) == parent_abs
    except ValueError:
        return False


def stage_jobs_for_colab_bridge(jobs: List[JobSpec], bridge_dir: str) -> Dict[str, Any]:
    """Copy local .blend files into Drive Bridge and write ACTIVE_QUEUE.json atomically."""
    bridge_abs = ensure_bridge_folder(bridge_dir)
    bridge_drive_root = os.path.dirname(bridge_abs)
    active_jobs = [j for j in jobs if j.enabled]
    if not active_jobs:
        raise ValueError("No active jobs to send to Colab Bridge.")

    created_at = time.strftime("%Y-%m-%d %H:%M:%S")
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

        input_rel_path = ""
        input_drive_id = ""
        input_size_bytes = 0
        input_md5 = ""

        if job.input_spec.kind == "local":
            src = os.path.abspath(job.input_spec.value)
            if not os.path.isfile(src):
                raise FileNotFoundError(f"[{job.tag}] Local .blend file not found: {src}")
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
                f"[{job.tag}] Input kind '{job.input_spec.kind}' is not supported in Drive Bridge. "
                "Choose a local .blend file or Google Drive link."
            )

        output_drive_id = ""
        output_drive_rel_path = ""
        output_rel_path = ""
        output_local_path = ""
        local_mirror_dir = ""

        if job.output_spec.kind == "gdrive_folder":
            output_drive_id = job.output_spec.value
        elif job.output_spec.kind == "local":
            out_abs = os.path.abspath(job.output_spec.value)
            if _is_subpath(out_abs, bridge_abs):
                os.makedirs(out_abs, exist_ok=True)
                output_rel_path = os.path.relpath(out_abs, bridge_abs).replace("\\", "/")
                output_local_path = out_abs
            elif (
                bridge_drive_root
                and _is_subpath(out_abs, bridge_drive_root)
                and out_abs.lower() != bridge_drive_root.lower()
            ):
                os.makedirs(out_abs, exist_ok=True)
                output_drive_rel_path = os.path.relpath(out_abs, bridge_drive_root).replace("\\", "/")
                output_local_path = out_abs
                output_rel_path = f"Jobs/{safe_lbl}/output"
                local_mirror_dir = out_abs
            else:
                os.makedirs(out_dir, exist_ok=True)
                output_rel_path = f"Jobs/{safe_lbl}/output"
                local_mirror_dir = out_abs
        else:
            os.makedirs(out_dir, exist_ok=True)
            output_rel_path = f"Jobs/{safe_lbl}/output"

        _write_json_atomic(
            os.path.join(job_root, "status.json"),
            {
                "manifest_created_at": created_at,
                "status": "QUEUED",
                "frames_expected": 0,
                "used_bridge_fallback": False,
                "all_complete": False,
                "moved_to_target": False,
                "cleaned_up": False,
            },
        )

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
                "output_drive_id": output_drive_id,
                "output_drive_rel_path": output_drive_rel_path,
                "output_local_path": output_local_path,
                "output_rel_path": output_rel_path,
                "local_mirror_dir": local_mirror_dir,
                "preset": job.preset,
                "camera_mode": job.camera_mode,
                "camera_name": job.camera_name or "",
                "frame_range": frame_range,
                "frame_step": int(job.frame_step) if job.frame_step else None,
                "resolution_x": int(job.resolution_x) if job.resolution_x else None,
                "resolution_y": int(job.resolution_y) if job.resolution_y else None,
                "resolution_scale": int(job.resolution_scale) if job.resolution_scale else 100,
                "custom_samples": int(job.custom_samples) if job.custom_samples else 0,
                "scene_name": job.scene_name or "",
                "render_engine": job.render_engine or "",
                "view_layer": job.view_layer or "",
                "color_tag": job.color_tag or "",
                "safety_guard": bool(job.guard.enabled),
                "max_crash_retries": int(job.guard.max_crash_retries),
                "on_job_error": job.guard.on_job_error,
            }
        )

    manifest = {
        "version": 1,
        "created_at": created_at,
        "bridge_dir": bridge_abs,
        "jobs": staged_jobs,
    }
    manifest_path = os.path.join(bridge_abs, ACTIVE_QUEUE_FILENAME)
    _write_json_atomic(manifest_path, manifest)

    return {
        "ok": True,
        "bridge_dir": bridge_abs,
        "manifest_path": manifest_path,
        "colab_url": COLAB_NOTEBOOK_URL,
        "staged_count": len(staged_jobs),
        "jobs": staged_jobs,
    }


def _find_subdir(base_dir: str, *names: str) -> str:
    if not base_dir or not os.path.isdir(base_dir):
        return ""
    for name in names:
        cand = os.path.join(base_dir, name)
        if os.path.isdir(cand):
            return cand
    return ""


def _dir_has_outputs(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    if _find_subdir(path, "frames", "01_FRAMES", "videos", "02_VIDEOS"):
        return True
    return os.path.isfile(os.path.join(path, "00_SCENE_AUDIT.json"))


def _scan_output_dir(scan_dir: str) -> Tuple[str, int, str, List[str], str, float]:
    frames_dir = _find_subdir(scan_dir, "frames", "01_FRAMES")
    videos_dir = _find_subdir(scan_dir, "videos", "02_VIDEOS")
    frames_synced = 0
    job_preview = ""
    job_prev_mtime = -1.0

    if frames_dir:
        for rdir, _, fns in os.walk(frames_dir):
            for fn in fns:
                low = fn.lower()
                if low.endswith((".png", ".exr")):
                    full = os.path.join(rdir, fn)
                    try:
                        if os.path.getsize(full) <= 0:
                            continue
                    except OSError:
                        continue
                    frames_synced += 1
                    if low.endswith(".png"):
                        try:
                            mt = os.path.getmtime(full)
                            if mt > job_prev_mtime:
                                job_prev_mtime = mt
                                job_preview = full
                        except OSError:
                            pass

    videos_synced: List[str] = []
    if videos_dir:
        for entry in sorted(os.scandir(videos_dir), key=lambda e: e.name.lower()):
            try:
                if entry.is_file() and entry.name.lower().endswith(".mp4") and os.path.getsize(entry.path) > 0:
                    videos_synced.append(entry.path)
            except OSError:
                pass

    return frames_dir, frames_synced, videos_dir, videos_synced, job_preview, job_prev_mtime


def scan_bridge_output_progress(
    bridge_dir: str,
    auto_mirror: bool = True,
    mirror_frames: bool = False,
) -> Dict[str, Any]:
    """Inspect synced Colab outputs and auto-move completed Bridge outputs cleanly without duplication."""
    bridge_abs = os.path.abspath(os.path.expanduser(bridge_dir))
    manifest_path = os.path.join(bridge_abs, ACTIVE_QUEUE_FILENAME)
    manifest = _read_json_safe(manifest_path)
    if not manifest:
        return {
            "has_active_queue": False,
            "created_at": "",
            "jobs": [],
            "total_frames_synced": 0,
            "total_frames_expected": 0,
            "latest_preview_path": "",
            "all_videos_ready": False,
        }

    manifest_created = str(manifest.get("created_at") or "")
    job_reports: List[Dict[str, Any]] = []
    total_synced = 0
    total_expected = 0
    best_preview = ""
    best_preview_mtime = -1.0

    for idx, j in enumerate(manifest.get("jobs", []), start=1):
        label = sanitize_label(str(j.get("label") or f"Job_{idx}"), f"Job_{idx}")
        job_root = os.path.join(bridge_abs, "Jobs", label)
        status_path = os.path.join(job_root, "status.json")
        status_doc = _read_json_safe(status_path)
        status_matches_manifest = bool(
            status_doc
            and (
                not manifest_created
                or not status_doc.get("manifest_created_at")
                or status_doc.get("manifest_created_at") == manifest_created
            )
        )

        out_rel = str(j.get("output_rel_path") or "").strip()
        direct_out = str(j.get("output_local_path") or "").strip()
        mirror_dir = str(j.get("local_mirror_dir") or "").strip()
        fallback_out = os.path.join(bridge_abs, *out_rel.replace("\\", "/").split("/")) if out_rel else ""

        fallback_differs_from_direct = bool(
            fallback_out and (not direct_out or os.path.abspath(fallback_out).lower() != os.path.abspath(direct_out).lower())
        )
        if fallback_differs_from_direct and _dir_has_outputs(fallback_out):
            scan_dir = fallback_out
            in_fallback = True
        elif direct_out and os.path.isdir(direct_out):
            scan_dir = direct_out
            in_fallback = False
        elif mirror_dir and os.path.isdir(mirror_dir) and _dir_has_outputs(mirror_dir):
            scan_dir = mirror_dir
            in_fallback = False
        elif fallback_out and os.path.isdir(fallback_out):
            scan_dir = fallback_out
            in_fallback = fallback_differs_from_direct
        else:
            scan_dir = ""
            in_fallback = False

        expected_frames = 0
        fr_str = str(j.get("frame_range") or "").strip()
        step_val = max(1, int(j.get("frame_step") or 1))
        if fr_str:
            try:
                fs, fe = parse_frame_range(fr_str)
                if fs is not None and fe is not None:
                    expected_frames = max(0, ((int(fe) - int(fs)) // step_val) + 1)
            except Exception:
                pass
        if expected_frames == 0 and status_matches_manifest:
            expected_frames = max(0, int(status_doc.get("frames_expected") or 0))
        if expected_frames == 0 and scan_dir:
            audit_path = os.path.join(scan_dir, "00_SCENE_AUDIT.json")
            audit = _read_json_safe(audit_path)
            if audit:
                try:
                    expected_frames = max(0, int(audit.get("frame_end", 0)) - int(audit.get("frame_start", 1)) + 1)
                except Exception:
                    pass

        frames_dir, frames_synced, videos_dir, videos_synced, job_preview, job_prev_mtime = _scan_output_dir(scan_dir)

        moved_to_target = bool(status_matches_manifest and status_doc.get("moved_to_target"))
        all_complete = bool(status_matches_manifest and status_doc.get("all_complete"))
        cleaned_up = bool(status_matches_manifest and status_doc.get("cleaned_up"))

        if auto_mirror and all_complete and status_matches_manifest:
            if (
                in_fallback
                and mirror_dir
                and os.path.abspath(mirror_dir).lower() != os.path.abspath(fallback_out).lower()
                and not moved_to_target
            ):
                frames_ready = expected_frames <= 0 or frames_synced >= expected_frames
                videos_ready = len(videos_synced) > 0 and all(
                    os.path.isfile(vp) and os.path.getsize(vp) > 0 for vp in videos_synced
                )
                if frames_ready and videos_ready:
                    os.makedirs(mirror_dir, exist_ok=True)
                    frames_ok = _move_dir_contents(frames_dir, os.path.join(mirror_dir, "frames")) if frames_dir else True
                    videos_ok = _move_dir_contents(videos_dir, os.path.join(mirror_dir, "videos")) if videos_dir else True
                    if frames_ok and videos_ok:
                        shutil.rmtree(fallback_out, ignore_errors=True)
                        shutil.rmtree(os.path.join(job_root, "input"), ignore_errors=True)
                        status_doc["moved_to_target"] = True
                        status_doc["cleaned_up"] = True
                        _write_json_atomic(status_path, status_doc)
                        moved_to_target = True
                        cleaned_up = True
                        scan_dir = mirror_dir
                        in_fallback = False
                        frames_dir, frames_synced, videos_dir, videos_synced, job_preview, job_prev_mtime = _scan_output_dir(
                            scan_dir
                        )
            elif (not in_fallback) and not cleaned_up:
                shutil.rmtree(os.path.join(job_root, "input"), ignore_errors=True)
                status_doc["cleaned_up"] = True
                _write_json_atomic(status_path, status_doc)
                cleaned_up = True

        if job_preview and job_prev_mtime > best_preview_mtime:
            best_preview_mtime = job_prev_mtime
            best_preview = job_preview

        mirrored_videos = (
            list(videos_synced) if ((moved_to_target or (not in_fallback and all_complete)) and videos_synced) else []
        )

        total_synced += frames_synced
        total_expected += expected_frames
        job_reports.append(
            {
                "tag": j.get("tag", f"P{idx}"),
                "label": label,
                "frames_synced": frames_synced,
                "frames_expected": expected_frames,
                "videos_synced": [os.path.basename(v) for v in videos_synced],
                "mirrored_videos": mirrored_videos,
                "local_mirror_dir": mirror_dir or direct_out,
                "latest_preview_path": job_preview,
                "output_dir": scan_dir,
                "live_frames_dir": frames_dir or scan_dir,
                "in_bridge_temp": bool(in_fallback),
                "moved_to_target": moved_to_target,
                "all_complete": all_complete,
                "cleaned_up": cleaned_up,
            }
        )

    return {
        "has_active_queue": True,
        "created_at": manifest_created,
        "jobs": job_reports,
        "total_frames_synced": total_synced,
        "total_frames_expected": total_expected,
        "latest_preview_path": best_preview,
        "all_videos_ready": bool(job_reports) and all(len(r["videos_synced"]) > 0 for r in job_reports),
    }

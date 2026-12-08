from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import queue
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from typing import Any, Callable, Dict, List, Optional

from .config import GuardConfig, JobSpec, PRESETS, sanitize_label
from .environment import (
    detect_blend_version,
    detect_gpu,
    find_ffmpeg,
    is_colab,
    resolve_colab_blender,
    select_local_blender,
)
from .storage import (
    DriveAuthRequiredError,
    GoogleDriveStorage,
    LocalStorage,
    StorageBackend,
    download_drive_file_via_api,
    download_public_gdrive_file,
    make_colab_drive_service,
    make_local_drive_service,
)


class GuardAbort(Exception):
    def __init__(self, reason: str, report: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.report = report or {}


class CancelledByUser(Exception):
    pass


def _script_path(name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_scripts", name)


def compute_png_mean_luma(png_path: str) -> float:
    """Compute approximate mean RGB brightness (0..255). Uses Pillow if available, else pure-stdlib PNG sampler."""
    try:
        import numpy as np  # type: ignore
        from PIL import Image as PILImage  # type: ignore

        return float(np.asarray(PILImage.open(png_path).convert("RGB"), dtype=np.float32).mean())
    except ImportError:
        pass

    with open(png_path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return 99.0

    pos = 8
    width = height = bit_depth = color_type = 0
    idat_parts: List[bytes] = []
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk_data) >= 13:
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk_data[:13])
            if interlace != 0:
                return 99.0
        elif ctype == b"IDAT":
            idat_parts.append(chunk_data)
        elif ctype == b"IEND":
            break

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    if color_type not in channels_map or bit_depth not in (8, 16) or width <= 0 or height <= 0:
        return 99.0

    channels = channels_map[color_type]
    bps = 2 if bit_depth == 16 else 1
    bpp = channels * bps
    stride = width * bpp
    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except Exception:
        return 99.0

    if len(raw) < height * (stride + 1):
        return 99.0

    def _paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    prev = bytearray(stride)
    total = 0
    samples = 0
    row_step = max(1, height // 64)
    # Must reconstruct every scanline up to sampled rows because filters reference prior row
    for y in range(height):
        off = y * (stride + 1)
        ftype = raw[off]
        row = bytearray(raw[off + 1 : off + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(a, b, c)) & 0xFF
        prev = row
        if y % row_step == 0:
            col_step = max(1, width // 64)
            color_ch = min(3, channels)
            for x in range(0, width, col_step):
                px = x * bpp
                for ch in range(color_ch):
                    total += row[px + ch * bps]
                    samples += 1
    return (total / samples) if samples else 99.0


def _build_units(audit: Dict[str, Any], camera_mode: str = "auto") -> List[Dict[str, str]]:
    renderable = audit.get("renderable_camera_names", [])
    detected_mode = audit.get("multi_cam_mode", "SINGLE_CAMERA")

    if camera_mode == "active_only":
        cams = [c["name"] for c in audit.get("cameras", []) if c.get("is_active")]
        cam0 = cams[0] if cams else (renderable[0] if renderable else "")
        return [{"unit_name": sanitize_label(cam0 or "MainCamera", "MainCamera"), "camera": cam0}]

    if camera_mode == "all_cameras" and renderable:
        return [{"unit_name": sanitize_label(c, "Camera"), "camera": c} for c in renderable]

    # auto mode
    if detected_mode == "TIMELINE_MARKERS":
        return [{"unit_name": "Timeline_MultiCam", "camera": ""}]
    if detected_mode == "MULTI_CAMERA_LOOP" and renderable:
        return [{"unit_name": sanitize_label(c, "Camera"), "camera": c} for c in renderable]
    cam0 = renderable[0] if renderable else ""
    return [{"unit_name": sanitize_label(cam0 or "MainCamera", "MainCamera"), "camera": cam0}]


def _emit(
    event_cb: Optional[Callable[[Dict[str, Any]], None]],
    kind: str,
    message: str,
    **data: Any,
) -> None:
    print(message, flush=True)
    if event_cb:
        event_cb({"type": kind, "message": message, **data})


def _terminate_proc(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=4)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=4)
        except Exception:
            pass


def _resolve_input_blend(
    job: JobSpec,
    backend_mode: str,
    work_dir: str,
    colab_svc: Optional[Any],
    local_drive_svc: Optional[Any],
    event_cb: Optional[Callable[[Dict[str, Any]], None]],
) -> str:
    spec = job.input_spec
    if spec.kind == "local":
        if not os.path.isfile(spec.value):
            raise FileNotFoundError(f"[{job.tag}] File .blend lokal tidak ditemukan: {spec.value}")
        return os.path.abspath(spec.value)

    if spec.kind == "colab_upload":
        raise RuntimeError(
            f"[{job.tag}] Input UPLOAD_LOKAL hanya bisa dipakai dari sesi Google Colab interaktif."
        )

    if spec.kind == "gdrive_file":
        dest = os.path.join(work_dir, f"{job.tag}_{job.label}.blend")
        _emit(event_cb, "download", f"[{job.tag}] Mengambil .blend dari Google Drive ({spec.value})...")
        if backend_mode == "colab":
            svc = colab_svc or make_colab_drive_service()
            _, meta = download_drive_file_via_api(
                svc,
                spec.value,
                dest,
                progress_cb=lambda pct: _emit(event_cb, "download_progress", f"[{job.tag}] DOWNLOAD={pct}%", pct=pct),
            )
            _emit(
                event_cb,
                "info",
                f"[{job.tag}] INPUT={meta.get('name', spec.value)} ({int(meta.get('size', 0)) / 1048576:.2f} MB)",
            )
            return dest

        # Local PC trying to download Drive file: try OAuth if ready, otherwise public URL
        svc = local_drive_svc
        if svc is None:
            try:
                svc = make_local_drive_service()
            except DriveAuthRequiredError:
                svc = None
        if svc is not None:
            download_drive_file_via_api(
                svc,
                spec.value,
                dest,
                progress_cb=lambda pct: _emit(event_cb, "download_progress", f"[{job.tag}] DOWNLOAD={pct}%", pct=pct),
            )
            return dest
        return download_public_gdrive_file(
            spec.value,
            dest,
            progress_cb=lambda pct: _emit(event_cb, "download_progress", f"[{job.tag}] DOWNLOAD={pct}%", pct=pct),
        )

    raise ValueError(f"[{job.tag}] Jenis target input tidak didukung: {spec.kind}")


def _resolve_output_storage(
    job: JobSpec,
    backend_mode: str,
    colab_svc: Optional[Any],
    local_drive_svc: Optional[Any],
) -> StorageBackend:
    spec = job.output_spec
    if spec.kind == "local":
        return LocalStorage(spec.value)
    if spec.kind == "gdrive_folder":
        if backend_mode == "colab":
            return GoogleDriveStorage(spec.value, make_colab_drive_service, svc=colab_svc, upload_pacing_sec=1.5)
        svc = local_drive_svc or make_local_drive_service()
        return GoogleDriveStorage(spec.value, make_local_drive_service, svc=svc, upload_pacing_sec=1.5)
    raise ValueError(
        f"[{job.tag}] Target output {spec.kind} harus diselesaikan oleh layer Colab sebelum memanggil run_job()."
    )


def _guard_stop(
    storage: StorageBackend,
    job: JobSpec,
    reason: str,
    camera: str,
    frame_num: Any,
    last_ok: Optional[int],
    extra: Optional[Dict[str, Any]] = None,
    event_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> None:
    report = {
        "project": job.tag,
        "label": job.label,
        "status": "GUARD_STOPPED",
        "reason": reason,
        "stopped_at_camera": camera or "TIMELINE",
        "stopped_at_frame": frame_num,
        "last_completed_frame": last_ok,
        "extra": extra or {},
        "utc": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        storage.upsert_bytes(
            storage.root_ref,
            "00_STOP_REPORT.json",
            json.dumps(report, indent=2).encode("utf-8"),
            "application/json",
        )
    except Exception as e:
        _emit(event_cb, "warn", f"WARN_STOP_REPORT={e}")
    _emit(
        event_cb,
        "guard_stop",
        f"GUARD_STOPPED|PROJECT={job.tag}|REASON={reason}|CAMERA={camera or 'TIMELINE'}|FRAME={frame_num}|LAST_COMPLETED={last_ok}",
        report=report,
    )
    raise GuardAbort(reason, report)


def _encode_unit_video(
    ffmpeg_bin: str,
    bbin: str,
    local_blend: str,
    storage: StorageBackend,
    videos_root_ref: str,
    staging: str,
    tag: str,
    uname: str,
    all_frames: List[int],
    f_step: int,
    fps: float,
    has_vse_audio: bool,
    work_dir: str,
    event_cb: Optional[Callable[[Dict[str, Any]], None]],
) -> None:
    audio_wav: Optional[str] = None
    if has_vse_audio:
        audio_wav = os.path.join(work_dir, f"{tag}_{uname}_audio.wav")
        safe_wav = audio_wav.replace("\\", "\\\\").replace("'", "\\'")
        mix = subprocess.run(
            [
                bbin,
                "-b",
                local_blend,
                "--python-expr",
                f"import bpy; bpy.ops.sound.mixdown(filepath='{safe_wav}', container='WAV', codec='PCM', accuracy=1024)",
            ],
            capture_output=True,
            text=True,
        )
        if mix.returncode != 0 or not os.path.isfile(audio_wav) or os.path.getsize(audio_wav) <= 1024:
            audio_wav = None
        else:
            ex_v = storage.list_files(videos_root_ref)
            wn = f"{uname}_audio.wav"
            storage.upload_file(videos_root_ref, wn, audio_wav, ex_v.get(wn, {}).get("id"), "audio/wav", wn not in ex_v)
            _emit(event_cb, "info", f"[{tag}:{uname}] AUDIO_UPLOADED=02_VIDEOS/{wn}")

    mp4_local = os.path.join(work_dir, f"{tag}_{uname}_master.mp4")
    fps_s = f"{max(1.0, fps):.4f}".rstrip("0").rstrip(".")
    ff: List[str] = [ffmpeg_bin, "-y"]

    contiguous = f_step == 1 and all_frames == list(range(all_frames[0], all_frames[-1] + 1))
    concat_file: Optional[str] = None
    if contiguous:
        ff.extend(["-framerate", fps_s, "-start_number", str(all_frames[0]), "-i", os.path.join(staging, "%04d.png")])
    else:
        concat_file = os.path.join(work_dir, f"{tag}_{uname}_frames.txt")
        dur = 1.0 / max(1.0, fps)
        with open(concat_file, "w", encoding="utf-8") as cf:
            for fn in all_frames:
                fp = os.path.join(staging, f"{fn:04d}.png").replace("\\", "/").replace("'", "'\\''")
                cf.write(f"file '{fp}'\n")
                cf.write(f"duration {dur:.6f}\n")
            last_fp = os.path.join(staging, f"{all_frames[-1]:04d}.png").replace("\\", "/").replace("'", "'\\''")
            cf.write(f"file '{last_fp}'\n")
        ff.extend(["-f", "concat", "-safe", "0", "-i", concat_file])

    if audio_wav:
        ff.extend(["-i", audio_wav])

    ff.extend(
        [
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-bsf:v",
            "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1",
        ]
    )
    if audio_wav:
        ff.extend(["-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-shortest"])
    ff.extend(["-movflags", "+faststart", mp4_local])
    subprocess.run(ff, check=True, capture_output=True, text=True)

    bd = subprocess.run(
        [ffmpeg_bin, "-i", mp4_local, "-vf", "blackdetect=d=0.05:pix_th=0.05", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    ex_v = storage.list_files(videos_root_ref)
    mn_mp4 = f"{uname}_master.mp4"
    storage.upload_file(videos_root_ref, mn_mp4, mp4_local, ex_v.get(mn_mp4, {}).get("id"), "video/mp4", mn_mp4 not in ex_v)
    _emit(
        event_cb,
        "video",
        f"[{tag}:{uname}] VIDEO_UPLOADED=02_VIDEOS/{mn_mp4} | blackdetect={'black_start' in (bd.stderr or '')}",
    )

    for tmp_p in (mp4_local, audio_wav, concat_file):
        if tmp_p and os.path.isfile(tmp_p):
            os.remove(tmp_p)


def run_job(
    job: JobSpec,
    backend: str = "auto",
    blender_bin: Optional[str] = None,
    work_dir: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    event_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    colab_svc: Optional[Any] = None,
    local_drive_svc: Optional[Any] = None,
) -> Dict[str, Any]:
    """Execute one Blender render job end-to-end with audit, safety guard, resume, and video pack."""
    if job.preset not in PRESETS:
        raise ValueError(f"Preset {job.preset!r} tidak dikenal.")

    backend_mode = ("colab" if is_colab() else "local") if backend == "auto" else backend
    if backend_mode not in ("local", "colab"):
        raise ValueError(f"backend harus 'auto', 'local', atau 'colab', bukan {backend!r}")

    own_temp = work_dir is None
    active_work = os.path.abspath(work_dir) if work_dir else tempfile.mkdtemp(prefix=f"brs_{job.tag}_")
    os.makedirs(active_work, exist_ok=True)

    try:
        gpu_info = detect_gpu()
        _emit(
            event_cb,
            "start",
            f"\n==================== [{job.tag}] {job.label} ({backend_mode.upper()}) ====================",
            job_tag=job.tag,
            job_label=job.label,
            gpu=gpu_info,
        )
        if gpu_info.get("warning"):
            _emit(event_cb, "warn", f"[{job.tag}] WARN_GPU: {gpu_info['warning']}")

        storage = _resolve_output_storage(job, backend_mode, colab_svc=colab_svc, local_drive_svc=local_drive_svc)
        local_blend = _resolve_input_blend(
            job, backend_mode, active_work, colab_svc=colab_svc, local_drive_svc=local_drive_svc, event_cb=event_cb
        )

        maj, mn = detect_blend_version(local_blend)
        fresh_blender = False
        if backend_mode == "colab":
            bbin, fresh_blender = resolve_colab_blender(maj, mn, gpu_info)
        else:
            sel = select_local_blender(maj, mn, explicit_bin=blender_bin, gpu_info=gpu_info)
            bbin = sel["binary"]
            for w in sel["warnings"]:
                _emit(event_cb, "warn", f"[{job.tag}] WARN_BLENDER: {w}")

        _emit(event_cb, "info", f"[{job.tag}] BLENDER={maj}.{mn} -> {bbin} (fresh={fresh_blender})")

        audit_path = os.path.join(active_work, f"{job.tag}_audit.json")
        env = dict(os.environ, RENDER_STUDIO_AUDIT_OUT=audit_path)
        ares = subprocess.run(
            [
                bbin,
                "-b",
                "--enable-autoexec",
                local_blend,
                "--python-exit-code",
                "1",
                "--python",
                _script_path("audit_scene.py"),
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        if ares.returncode != 0 or not os.path.isfile(audit_path):
            err_tail = ((ares.stderr or "") + "\n" + (ares.stdout or ""))[-800:]
            if job.guard.enabled:
                _guard_stop(storage, job, "BLENDER_AUDIT_FAILED", "AUDIT", 0, None, {"stderr": err_tail}, event_cb)
            raise RuntimeError(f"[{job.tag}] Audit gagal: {err_tail}")

        with open(audit_path, "rb") as fh:
            audit_bytes = fh.read()
        audit = json.loads(audit_bytes.decode("utf-8"))
        storage.upsert_bytes(storage.root_ref, "00_SCENE_AUDIT.json", audit_bytes, "application/json")
        _emit(
            event_cb,
            "audit",
            f"[{job.tag}] AUDIT: {audit['render_engine']} | {audit['resolution_x']}x{audit['resolution_y']}@{audit['fps']:.0f}fps | "
            f"mode={audit['multi_cam_mode']} | frames={audit['frame_start']}..{audit['frame_end']} | "
            f"comp_nodes={audit['compositor_node_count']}(undef={len(audit['compositor_undefined_nodes'])}) | "
            f"missing_img={len(audit['missing_images'])}",
            audit=audit,
        )

        if job.guard.enabled:
            if audit.get("missing_images"):
                _guard_stop(
                    storage, job, "MISSING_PACKED_IMAGES", "AUDIT", "PRE_RENDER_AUDIT", None,
                    {"missing": audit["missing_images"]}, event_cb,
                )
            if audit.get("missing_libraries"):
                _guard_stop(
                    storage, job, "MISSING_LINKED_LIBRARIES", "AUDIT", "PRE_RENDER_AUDIT", None,
                    {"missing_libraries": audit["missing_libraries"]}, event_cb,
                )
            if audit.get("compositor_undefined_nodes"):
                _guard_stop(
                    storage, job, "UNDEFINED_COMPOSITOR_NODES", "AUDIT", "PRE_RENDER_AUDIT", None,
                    {"undef": audit["compositor_undefined_nodes"]}, event_cb,
                )
            if job.preset != "preserve_blend" and audit.get("render_engine") != "CYCLES":
                _guard_stop(
                    storage, job, f"UNSUPPORTED_ENGINE_{audit.get('render_engine')}", "AUDIT", "PRE_RENDER_AUDIT", None,
                    None, event_cb,
                )

        units = _build_units(audit, camera_mode=job.camera_mode)
        s_f = job.frame_start if job.frame_start is not None else int(audit["frame_start"])
        e_f = job.frame_end if job.frame_end is not None else int(audit["frame_end"])
        f_step = max(1, int(audit.get("frame_step", 1)))
        if e_f < s_f:
            raise ValueError(f"[{job.tag}] Frame akhir ({e_f}) < frame awal ({s_f}).")
        all_frames = list(range(s_f, e_f + 1, f_step))

        preset_cfg = PRESETS[job.preset]
        preset_json = json.dumps(preset_cfg)
        worker_script = _script_path("render_worker.py")

        if job.guard.enabled:
            bench_dir = os.path.join(active_work, f"{job.tag}_bench")
            bench_comp = os.path.join(active_work, f"{job.tag}_comp_extra")
            bench_frame = int((s_f + e_f) // 2)
            bcmd = [
                bbin,
                "-b",
                "--enable-autoexec",
                local_blend,
                "--python-exit-code",
                "1",
                "--python",
                worker_script,
                "--",
                "--mode",
                "bench",
                "--preset-json",
                preset_json,
                "--camera",
                units[0]["camera"],
                "--out-dir",
                bench_dir,
                "--comp-extra-dir",
                bench_comp,
                "--unit-name",
                "BENCH",
                "--bench-frame",
                str(bench_frame),
            ]
            if job.allow_cpu:
                bcmd.append("--allow-cpu")

            bproc = subprocess.run(bcmd, capture_output=True, text=True)
            mb = re.search(r"BENCH_READY\|([^|]+)\|(-?\d+)\|([\d.]+)", bproc.stdout or "")
            if bproc.returncode != 0 or not mb:
                _guard_stop(
                    storage, job, "BENCH_FAILED", units[0]["unit_name"], bench_frame, None,
                    {"stderr": ((bproc.stderr or "") + "\n" + (bproc.stdout or ""))[-800:]}, event_cb,
                )

            bp, bf, bs = mb.group(1), int(mb.group(2)), float(mb.group(3))
            bsz = os.path.getsize(bp)
            storage.upload_file(storage.root_ref, "00_BENCHMARK_PREVIEW" + os.path.splitext(bp)[1], bp, None, "image/png", False)
            luma = compute_png_mean_luma(bp) if bp.lower().endswith(".png") and bsz > 1024 else 99.0
            _emit(event_cb, "bench", f"[{job.tag}] BENCH_FRAME={bf} | SEC={bs:.2f}s | SIZE_KB={bsz/1024:.1f} | LUMA={luma:.2f}")
            if bsz <= job.guard.min_frame_bytes or luma < job.guard.min_bench_luma:
                _guard_stop(
                    storage, job, f"BENCH_BLACK_OR_CORRUPT(bytes={bsz},luma={luma:.2f})", units[0]["unit_name"], bf, None,
                    None, event_cb,
                )
            if (not fresh_blender) and (not job.allow_cpu) and bs > job.guard.max_bench_sec:
                _guard_stop(
                    storage, job, f"BENCH_TOO_SLOW({bs:.2f}s>{job.guard.max_bench_sec}s)", units[0]["unit_name"], bf, None,
                    None, event_cb,
                )

        frames_root_ref = storage.ensure_folder(storage.root_ref, "01_FRAMES")
        videos_root_ref = storage.ensure_folder(storage.root_ref, "02_VIDEOS")
        logs_root_ref = storage.ensure_folder(storage.root_ref, "03_LOGS_AND_STATE")

        orig_fmt = audit.get("file_format", "PNG")
        ext = ".exr" if (preset_cfg.get("preserve_exr", True) and "OPEN_EXR" in orig_fmt) else ".png"
        ffmpeg_bin = find_ffmpeg()
        state_doc: Dict[str, Any] = {"project": job.tag, "label": job.label, "units": {}, "status": "RUNNING", "updated_at": ""}

        for u in units:
            if cancel_event and cancel_event.is_set():
                raise CancelledByUser("Dibatalkan oleh user.")

            uname, ucam = u["unit_name"], u["camera"]
            ufid = storage.ensure_folder(frames_root_ref, uname)
            ex_map = storage.list_files(ufid)
            missing = [fn for fn in all_frames if ex_map.get(f"{fn:04d}{ext}", {}).get("size", 0) <= job.guard.min_frame_bytes]
            _emit(
                event_cb,
                "unit_start",
                f"\n=== [{job.tag}:{uname}] Existing={len(all_frames)-len(missing)}/{len(all_frames)} | ToRender={len(missing)} ===",
                existing=len(all_frames) - len(missing),
                total=len(all_frames),
                to_render=len(missing),
                unit=uname,
            )

            staging = os.path.join(active_work, f"{job.tag}_staging", uname)
            comp_extra = os.path.join(active_work, f"{job.tag}_comp_extra")
            os.makedirs(staging, exist_ok=True)
            t0 = time.time()
            done_now = 0
            cur_frame: Optional[int] = None
            consec_slow: List[tuple[int, float]] = []
            last_ok = max([fn for fn in all_frames if fn not in missing], default=None)

            if missing:
                cmd = [
                    bbin,
                    "-b",
                    "--enable-autoexec",
                    local_blend,
                    "--python-exit-code",
                    "1",
                    "--python",
                    worker_script,
                    "--",
                    "--mode",
                    "frames",
                    "--preset-json",
                    preset_json,
                    "--camera",
                    ucam,
                    "--frames-json",
                    json.dumps(missing),
                    "--out-dir",
                    staging,
                    "--comp-extra-dir",
                    comp_extra,
                    "--unit-name",
                    uname,
                ]
                if job.allow_cpu:
                    cmd.append("--allow-cpu")

                futs = []
                lq: queue.Queue[Optional[str]] = queue.Queue()
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                threading.Thread(
                    target=lambda: ([lq.put(ln) for ln in proc.stdout], lq.put(None)),  # type: ignore
                    daemon=True,
                ).start()
                g_reason: Optional[str] = None
                g_frame: Optional[int] = None
                state_fid: Optional[str] = None

                with ThreadPoolExecutor(max_workers=1) as pool:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            _terminate_proc(proc)
                            for fut in futs:
                                fut.result()
                            raise CancelledByUser("Dihentikan oleh user.")

                        wd = job.guard.first_frame_watchdog_sec if (done_now == 0 and not job.guard.enabled) else job.guard.frame_watchdog_sec
                        try:
                            line = lq.get(timeout=min(2.0, wd) if cancel_event else wd)
                        except queue.Empty:
                            if cancel_event:
                                # Re-check cancel every 2s until total watchdog expires
                                wait_start = getattr(proc, "_last_activity", time.time())
                                if time.time() - wait_start < wd:
                                    continue
                            g_reason, g_frame = f"FRAME_TIMEOUT_GT_{wd}S", cur_frame
                            _terminate_proc(proc)
                            break

                        setattr(proc, "_last_activity", time.time())
                        if line is None:
                            break
                        if "RAYTRACED_DEVICE=" in line or "Error" in line or "Traceback" in line:
                            _emit(event_cb, "blender_log", line.rstrip("\r\n"))

                        if line.startswith("FRAME_START|"):
                            cur_frame = int(line.strip().split("|")[1])
                        elif line.startswith("FRAME_READY|"):
                            _, fp, fn, fnum_s, dt_s = line.strip().split("|")
                            fnum_i, dt_f = int(fnum_s), float(dt_s)
                            fsize = os.path.getsize(fp)
                            if fsize <= job.guard.min_frame_bytes:
                                g_reason, g_frame = f"CORRUPT_FRAME({fsize}B)", fnum_i
                                _terminate_proc(proc)
                                break
                            ex_id = ex_map.get(fn, {}).get("id")
                            futs.append(
                                pool.submit(storage.upload_file, ufid, fn, fp, ex_id, "image/png", ex_id is None)
                            )
                            done_now += 1
                            last_ok = fnum_i

                            if job.guard.enabled:
                                if dt_f > job.guard.max_single_frame_sec:
                                    g_reason, g_frame = (
                                        f"SINGLE_FRAME_TOO_SLOW({dt_f:.2f}s>{job.guard.max_single_frame_sec}s)",
                                        fnum_i,
                                    )
                                    _terminate_proc(proc)
                                    break
                                consec_slow = (
                                    consec_slow + [(fnum_i, dt_f)]
                                    if dt_f > job.guard.max_consec_slow_sec
                                    else []
                                )
                                if len(consec_slow) >= job.guard.max_consec_slow_count:
                                    g_reason, g_frame = (
                                        f"{job.guard.max_consec_slow_count}_CONSECUTIVE_FRAMES_GT_{job.guard.max_consec_slow_sec}S({consec_slow})",
                                        fnum_i,
                                    )
                                    _terminate_proc(proc)
                                    break

                            avg = (time.time() - t0) / done_now
                            rem = (len(missing) - done_now) * avg / 60.0
                            if done_now % 5 == 0 or done_now == len(missing) or len(missing) <= 10:
                                _emit(
                                    event_cb,
                                    "progress",
                                    f"[{job.tag}:{uname}] {done_now}/{len(missing)} (frame {fnum_i}) | "
                                    f"el {(time.time()-t0)/60:.1f}m | last {dt_f:.2f}s | avg {avg:.2f}s | ETA {rem:.1f}m",
                                    done=done_now,
                                    total=len(missing),
                                    frame=fnum_i,
                                    last_sec=dt_f,
                                    avg_sec=avg,
                                    eta_min=rem,
                                    unit=uname,
                                )
                            if done_now % 20 == 0 or done_now == len(missing):
                                state_doc["units"][uname] = {
                                    "done_this_run": done_now,
                                    "last_frame": fnum_i,
                                    "remaining": len(missing) - done_now,
                                }
                                state_doc["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                                try:
                                    r_st = storage.upsert_bytes(
                                        logs_root_ref,
                                        "render_state.json",
                                        json.dumps(state_doc, indent=2).encode("utf-8"),
                                        "application/json",
                                        state_fid,
                                    )
                                    state_fid = r_st.get("id", state_fid)
                                except Exception as se:
                                    _emit(event_cb, "warn", f"WARN_STATE={se}")

                            if shutil.disk_usage(active_work).free < 2 * 1024**3:
                                _emit(event_cb, "warn", f"[{job.tag}] WARN_DISK_LOW: sisa disk kerja < 2 GB.")

                    rc = proc.wait()
                    for fut in futs:
                        fut.result()

                if g_reason:
                    if job.guard.enabled:
                        _guard_stop(storage, job, g_reason, ucam or uname, g_frame, last_ok, None, event_cb)
                    raise RuntimeError(f"[{job.tag}] {g_reason} at frame {g_frame}")
                if rc != 0:
                    if job.guard.enabled:
                        _guard_stop(storage, job, f"BLENDER_RC_{rc}", ucam or uname, cur_frame, last_ok, None, event_cb)
                    raise RuntimeError(f"[{job.tag}] Blender exit {rc} at frame {cur_frame}")

            uc_dir = os.path.join(comp_extra, uname)
            if os.path.isdir(uc_dir):
                ex_p = storage.ensure_folder(frames_root_ref, f"{uname}_compositor_outputs")
                for rdp, _, fns in os.walk(uc_dir):
                    rel = os.path.relpath(rdp, uc_dir)
                    tfid = ex_p if rel == "." else storage.ensure_folder(ex_p, sanitize_label(rel))
                    ex_e = storage.list_files(tfid)
                    for fn in fns:
                        lp = os.path.join(rdp, fn)
                        if os.path.getsize(lp) > 0:
                            ex_eid = ex_e.get(fn, {}).get("id")
                            storage.upload_file(tfid, fn, lp, ex_eid, "application/octet-stream", ex_eid is None)

            ref = storage.list_files(ufid)
            ok_frames = [fn for fn in all_frames if ref.get(f"{fn:04d}{ext}", {}).get("size", 0) > job.guard.min_frame_bytes]
            if len(ok_frames) == len(all_frames) and ext == ".png" and ffmpeg_bin:
                _emit(event_cb, "info", f"[{job.tag}:{uname}] 100% frames OK ({len(ok_frames)}). Packing MP4 & audio...")
                for fn in all_frames:
                    fname = f"{fn:04d}{ext}"
                    lp = os.path.join(staging, fname)
                    if not (os.path.isfile(lp) and os.path.getsize(lp) > job.guard.min_frame_bytes):
                        storage.download_file(ref[fname]["id"], lp)
                _encode_unit_video(
                    ffmpeg_bin,
                    bbin,
                    local_blend,
                    storage,
                    videos_root_ref,
                    staging,
                    job.tag,
                    uname,
                    all_frames,
                    f_step,
                    float(audit["fps"]),
                    audit.get("vse_audio_strips", 0) > 0,
                    active_work,
                    event_cb,
                )
            elif len(ok_frames) == len(all_frames) and ext == ".png" and not ffmpeg_bin:
                _emit(event_cb, "warn", f"[{job.tag}:{uname}] FFmpeg tidak ditemukan; frame PNG selesai tanpa MP4.")
            shutil.rmtree(staging, ignore_errors=True)

        vmap = storage.list_files(videos_root_ref)
        summary: Dict[str, Any] = {
            "project": job.tag,
            "label": job.label,
            "output": storage.describe(),
            "output_root_ref": storage.root_ref,
            "units": {},
            "all_complete": True,
            "verified_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for u in units:
            uname = u["unit_name"]
            ufid = storage.find_folder(frames_root_ref, uname)
            fmap = storage.list_files(ufid) if ufid else {}
            ok = sum(1 for fn in all_frames if fmap.get(f"{fn:04d}{ext}", {}).get("size", 0) > job.guard.min_frame_bytes)
            mp4_name = f"{uname}_master.mp4"
            mp4_sz = vmap.get(mp4_name, {}).get("size", 0)
            require_mp4 = ext == ".png" and ffmpeg_bin is not None
            u_ok = (ok == len(all_frames)) and ((not require_mp4) or (mp4_sz > job.guard.min_frame_bytes))
            if not u_ok:
                summary["all_complete"] = False
            summary["units"][uname] = {
                "frames_ok": ok,
                "frames_expected": len(all_frames),
                "mp4_name": mp4_name if require_mp4 else None,
                "mp4_size_mb": round(mp4_sz / 1048576, 2),
                "unit_ok": u_ok,
            }
            _emit(
                event_cb,
                "verify",
                f"{job.tag}_VERIFY[{uname}]: frames={ok}/{len(all_frames)} | mp4={mp4_name} ({mp4_sz/1048576:.2f} MB) | OK={u_ok}",
            )

        storage.upsert_bytes(
            storage.root_ref, "00_FINAL_SUMMARY.json", json.dumps(summary, indent=2).encode("utf-8"), "application/json"
        )
        _emit(
            event_cb,
            "done",
            f"{job.tag}_ALL_DONE_VERIFIED={'TRUE' if summary['all_complete'] else 'FALSE'}",
            summary=summary,
        )
        return summary
    finally:
        if own_temp:
            shutil.rmtree(active_work, ignore_errors=True)


def run_queue(
    jobs: List[JobSpec],
    backend: str = "auto",
    blender_bin: Optional[str] = None,
    work_dir: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    event_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    colab_svc: Optional[Any] = None,
    local_drive_svc: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for job in jobs:
        if cancel_event and cancel_event.is_set():
            raise CancelledByUser("Antrean dihentikan oleh user.")
        try:
            res = run_job(
                job,
                backend=backend,
                blender_bin=blender_bin,
                work_dir=work_dir,
                cancel_event=cancel_event,
                event_cb=event_cb,
                colab_svc=colab_svc,
                local_drive_svc=local_drive_svc,
            )
            results.append(res)
        except GuardAbort as ga:
            _emit(event_cb, "warn", f"[{job.tag}] Safety Guard aktif — antrean berhenti aman agar runtime/kuota aman.")
            results.append({"project": job.tag, "status": "GUARD_STOPPED", "report": ga.report})
            break
    return results

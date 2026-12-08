from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple


PRESETS: Dict[str, Dict[str, object]] = {
    "opsi_a_studio": {
        "description": "Studio seimbang (128 samples, adaptive 0.015, 8 bounces, OIDN CPU, 16-bit PNG/EXR, AgX)",
        "preserve_scene_settings": False,
        "samples": 128,
        "use_adaptive_sampling": True,
        "adaptive_threshold": 0.015,
        "max_bounces": 8,
        "diffuse_bounces": 3,
        "glossy_bounces": 4,
        "transmission_bounces": 6,
        "transparent_max_bounces": 8,
        "volume_bounces": 2,
        "caustics_reflective": False,
        "caustics_refractive": False,
        "color_depth": "16",
        "preserve_exr": True,
    },
    "draft_fast": {
        "description": "Cepat untuk preview/test (48 samples, adaptive 0.03, 6 bounces, 8-bit PNG)",
        "preserve_scene_settings": False,
        "samples": 48,
        "use_adaptive_sampling": True,
        "adaptive_threshold": 0.03,
        "max_bounces": 6,
        "diffuse_bounces": 2,
        "glossy_bounces": 3,
        "transmission_bounces": 4,
        "transparent_max_bounces": 6,
        "volume_bounces": 1,
        "caustics_reflective": False,
        "caustics_refractive": False,
        "color_depth": "8",
        "preserve_exr": False,
    },
    "ultra_final": {
        "description": "Kualitas maksimal (256 samples, adaptive 0.01, 12 bounces, 16-bit PNG/EXR, AgX)",
        "preserve_scene_settings": False,
        "samples": 256,
        "use_adaptive_sampling": True,
        "adaptive_threshold": 0.01,
        "max_bounces": 12,
        "diffuse_bounces": 4,
        "glossy_bounces": 4,
        "transmission_bounces": 8,
        "transparent_max_bounces": 8,
        "volume_bounces": 2,
        "caustics_reflective": False,
        "caustics_refractive": False,
        "color_depth": "16",
        "preserve_exr": True,
    },
    "preserve_blend": {
        "description": "Ikuti persis setting samples & format asli file .blend (hanya aktifkan GPU + Compositor CPU)",
        "preserve_scene_settings": True,
        "color_depth": None,
        "preserve_exr": True,
    },
}

VALID_CAMERA_MODES = ("auto", "active_only", "all_cameras")
VALID_ERROR_POLICIES = ("skip", "stop")
VALID_POST_ACTIONS = ("none", "sleep", "hibernate", "shutdown")
VALID_TARGET_KINDS = (
    "local",
    "gdrive_file",
    "gdrive_folder",
    "colab_upload",
    "colab_download",
    "colab_drive_and_download",
)

_RE_DRIVE_FILE = re.compile(r"https?://drive\.google\.com/file/d/([A-Za-z0-9_-]{15,})")
_RE_DRIVE_FOLDER = re.compile(r"https?://drive\.google\.com/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]{15,})")
_RE_DRIVE_OPEN_ID = re.compile(r"https?://(?:drive|docs)\.google\.com/[^\s]*[?&]id=([A-Za-z0-9_-]{15,})")
_RE_BARE_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


@dataclass
class TargetSpec:
    kind: str
    value: str
    raw: str

    def is_drive(self) -> bool:
        return self.kind in ("gdrive_file", "gdrive_folder", "colab_drive_and_download")


@dataclass
class GuardConfig:
    enabled: bool = True
    min_frame_bytes: int = 10240
    min_bench_luma: float = 2.0
    max_bench_sec: float = 150.0
    max_single_frame_sec: float = 240.0
    max_consec_slow_sec: float = 150.0
    max_consec_slow_count: int = 3
    first_frame_watchdog_sec: int = 720
    frame_watchdog_sec: int = 300
    max_crash_retries: int = 2
    on_job_error: str = "skip"

    def __post_init__(self) -> None:
        if self.on_job_error not in VALID_ERROR_POLICIES:
            raise ValueError(f"on_job_error harus salah satu dari {VALID_ERROR_POLICIES}, bukan {self.on_job_error!r}")


@dataclass
class JobSpec:
    tag: str
    label: str
    input_spec: TargetSpec
    output_spec: TargetSpec
    preset: str = "opsi_a_studio"
    camera_mode: str = "auto"
    frame_start: Optional[int] = None
    frame_end: Optional[int] = None
    guard: GuardConfig = field(default_factory=GuardConfig)
    allow_cpu: bool = False
    backup_to_drive_if_local_download: bool = True
    zip_frames_for_download: bool = False
    enabled: bool = True
    resolution_scale: Optional[int] = None
    custom_samples: Optional[int] = None
    scene_name: str = ""

    def __post_init__(self) -> None:
        if self.resolution_scale is not None and not (10 <= int(self.resolution_scale) <= 200):
            raise ValueError(f"resolution_scale harus 10..200, bukan {self.resolution_scale!r}")
        if self.custom_samples is not None and int(self.custom_samples) <= 0:
            raise ValueError(f"custom_samples harus > 0, bukan {self.custom_samples!r}")


def sanitize_label(name: str, fallback: str = "RenderJob") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("_.")
    return cleaned or fallback


def _strip_quotes(text: str) -> str:
    s = (text or "").strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1].strip()
    return s


def parse_target(raw: str, role: str = "input") -> TargetSpec:
    """Parse local paths, Google Drive URLs/IDs, or Colab special tokens."""
    if role not in ("input", "output"):
        raise ValueError(f"role harus 'input' atau 'output', bukan {role!r}")

    cleaned = _strip_quotes(raw)
    if not cleaned:
        raise ValueError(f"Target {role} tidak boleh kosong.")

    upper = cleaned.upper()
    if role == "input" and upper in ("UPLOAD_LOKAL", "LOCAL_UPLOAD", "UPLOAD"):
        return TargetSpec(kind="colab_upload", value="UPLOAD_LOKAL", raw=raw)
    if role == "output" and upper in ("DOWNLOAD_LOKAL", "LOCAL_DOWNLOAD", "DOWNLOAD"):
        return TargetSpec(kind="colab_download", value="DOWNLOAD_LOKAL", raw=raw)
    if role == "output" and upper in ("DRIVE_AND_DOWNLOAD", "COLAB_DRIVE_AND_DOWNLOAD"):
        return TargetSpec(kind="colab_drive_and_download", value="DRIVE_AND_DOWNLOAD", raw=raw)

    if cleaned.lower().startswith("gdrive-folder:"):
        fid = cleaned.split(":", 1)[1].strip()
        return TargetSpec(kind="gdrive_folder", value=fid, raw=raw)
    if cleaned.lower().startswith("gdrive:"):
        fid = cleaned.split(":", 1)[1].strip()
        kind = "gdrive_folder" if role == "output" else "gdrive_file"
        return TargetSpec(kind=kind, value=fid, raw=raw)

    m_folder = _RE_DRIVE_FOLDER.search(cleaned)
    if m_folder:
        return TargetSpec(kind="gdrive_folder", value=m_folder.group(1), raw=raw)

    m_file = _RE_DRIVE_FILE.search(cleaned)
    if m_file:
        return TargetSpec(kind="gdrive_file", value=m_file.group(1), raw=raw)

    m_open = _RE_DRIVE_OPEN_ID.search(cleaned)
    if m_open:
        kind = "gdrive_folder" if role == "output" else "gdrive_file"
        return TargetSpec(kind=kind, value=m_open.group(1), raw=raw)

    expanded = os.path.expanduser(cleaned)
    if (
        _RE_BARE_DRIVE_ID.match(cleaned)
        and "/" not in cleaned
        and "\\" not in cleaned
        and not cleaned.lower().endswith(".blend")
        and not os.path.exists(expanded)
    ):
        kind = "gdrive_folder" if role == "output" else "gdrive_file"
        return TargetSpec(kind=kind, value=cleaned, raw=raw)

    return TargetSpec(kind="local", value=expanded, raw=raw)


def parse_frame_range(spec: str) -> Tuple[Optional[int], Optional[int]]:
    """Parse '', '1..100', '1-100', '0:575', or '42' into (start, end)."""
    s = (spec or "").strip()
    if not s:
        return None, None
    if re.fullmatch(r"-?\d+", s):
        v = int(s)
        return v, v
    m = re.fullmatch(r"(-?\d+)\s*(?:\.\.|:|-)\s*(-?\d+)", s)
    if not m:
        raise ValueError(
            f"Format frame range tidak dikenali: {spec!r}. Pakai contoh: '1..250', '0-575', '10:120', atau '42'."
        )
    a, b = int(m.group(1)), int(m.group(2))
    if b < a:
        raise ValueError(f"Frame akhir ({b}) lebih kecil dari frame awal ({a}).")
    return a, b


def infer_label_from_input(target: TargetSpec, index: int = 1) -> str:
    if target.kind == "local":
        base = os.path.splitext(os.path.basename(target.value))[0]
        return sanitize_label(base, f"Job_{index}")
    if target.kind == "colab_upload":
        return f"UploadJob_{index}"
    return sanitize_label(f"Drive_{target.value[:10]}", f"Job_{index}")


def parse_queue_text(
    text: str,
    preset: str = "opsi_a_studio",
    camera_mode: str = "auto",
    frame_range: str = "",
    guard: Optional[GuardConfig] = None,
    allow_cpu: bool = False,
    backup_to_drive_if_local_download: bool = True,
    zip_frames_for_download: bool = False,
    resolution_scale: Optional[int] = None,
    custom_samples: Optional[int] = None,
    scene_name: str = "",
) -> List[JobSpec]:
    """Parse multiline or semicolon-separated render jobs into JobSpecs.

    Supported formats per line:
      Label :: input => output
      input => output
      input | output
    """
    if preset not in PRESETS:
        raise ValueError(f"Preset {preset!r} tidak dikenal. Pilih: {list(PRESETS)}")
    if camera_mode not in VALID_CAMERA_MODES:
        raise ValueError(f"camera_mode {camera_mode!r} tidak dikenal. Pilih: {VALID_CAMERA_MODES}")

    f_start, f_end = parse_frame_range(frame_range)
    guard_cfg = guard if guard is not None else GuardConfig()

    raw_items: List[str] = []
    for line in (text or "").splitlines():
        line_s = line.strip()
        if not line_s or line_s.startswith("#"):
            continue
        for part in line_s.split(";"):
            p = part.strip()
            if p and not p.startswith("#"):
                raw_items.append(p)

    jobs: List[JobSpec] = []
    for idx, item in enumerate(raw_items, start=1):
        custom_label: Optional[str] = None
        body = item
        if "::" in body:
            lbl_part, body = body.split("::", 1)
            custom_label = sanitize_label(lbl_part)

        if "=>" in body:
            in_raw, out_raw = body.split("=>", 1)
        elif "|" in body:
            in_raw, out_raw = body.split("|", 1)
        else:
            raise ValueError(
                f"Baris antrean #{idx} harus memakai pemisah '=>' atau '|': {item!r}"
            )

        in_spec = parse_target(in_raw, role="input")
        out_spec = parse_target(out_raw, role="output")
        label = custom_label or infer_label_from_input(in_spec, index=idx)
        jobs.append(
            JobSpec(
                tag=f"P{idx}",
                label=label,
                input_spec=in_spec,
                output_spec=out_spec,
                preset=preset,
                camera_mode=camera_mode,
                frame_start=f_start,
                frame_end=f_end,
                guard=guard_cfg,
                allow_cpu=allow_cpu,
                backup_to_drive_if_local_download=backup_to_drive_if_local_download,
                zip_frames_for_download=zip_frames_for_download,
                enabled=True,
                resolution_scale=resolution_scale,
                custom_samples=custom_samples,
                scene_name=scene_name,
            )
        )
    return jobs


def job_to_dict(job: JobSpec) -> Dict[str, object]:
    """Serialize JobSpec into a JSON-friendly dictionary."""
    frames_str = ""
    if job.frame_start is not None and job.frame_end is not None:
        frames_str = str(job.frame_start) if job.frame_start == job.frame_end else f"{job.frame_start}..{job.frame_end}"
    return {
        "tag": job.tag,
        "label": job.label,
        "input": job.input_spec.raw or job.input_spec.value,
        "output": job.output_spec.raw or job.output_spec.value,
        "preset": job.preset,
        "camera_mode": job.camera_mode,
        "frames": frames_str,
        "enabled": bool(job.enabled),
        "allow_cpu": bool(job.allow_cpu),
        "resolution_scale": job.resolution_scale,
        "custom_samples": job.custom_samples,
        "scene_name": job.scene_name,
        "guard_enabled": bool(job.guard.enabled),
        "max_crash_retries": int(job.guard.max_crash_retries),
        "on_job_error": job.guard.on_job_error,
        "backup_to_drive_if_local_download": bool(job.backup_to_drive_if_local_download),
        "zip_frames_for_download": bool(job.zip_frames_for_download),
    }


def job_from_dict(data: Dict[str, object], index: int = 1) -> JobSpec:
    """Deserialize dictionary back into JobSpec safely."""
    in_spec = parse_target(str(data["input"]), role="input")
    out_spec = parse_target(str(data["output"]), role="output")
    f_start, f_end = parse_frame_range(str(data.get("frames") or ""))
    raw_lbl = str(data.get("label") or "").strip()
    lbl = sanitize_label(raw_lbl) if raw_lbl else infer_label_from_input(in_spec, index=index)
    res_raw = data.get("resolution_scale")
    samp_raw = data.get("custom_samples")
    res_scale = int(res_raw) if res_raw not in (None, "", 0, "0") else None
    cust_samp = int(samp_raw) if samp_raw not in (None, "", 0, "0") else None
    guard = GuardConfig(
        enabled=bool(data.get("guard_enabled", True)),
        max_crash_retries=int(data.get("max_crash_retries", 2)),
        on_job_error=str(data.get("on_job_error", "skip") or "skip"),
    )
    return JobSpec(
        tag=str(data.get("tag") or f"P{index}"),
        label=lbl,
        input_spec=in_spec,
        output_spec=out_spec,
        preset=str(data.get("preset") or "opsi_a_studio"),
        camera_mode=str(data.get("camera_mode") or "auto"),
        frame_start=f_start,
        frame_end=f_end,
        guard=guard,
        allow_cpu=bool(data.get("allow_cpu", False)),
        backup_to_drive_if_local_download=bool(data.get("backup_to_drive_if_local_download", True)),
        zip_frames_for_download=bool(data.get("zip_frames_for_download", False)),
        enabled=bool(data.get("enabled", True)),
        resolution_scale=res_scale,
        custom_samples=cust_samp,
        scene_name=str(data.get("scene_name") or "").strip(),
    )


_QUICK_CONFIG_KEYS = (
    "input_blend",
    "output_folder",
    "job_label",
    "multi_job_queue",
    "quality_preset",
    "camera_mode",
    "frame_range",
    "resolution_scale",
    "custom_samples",
    "scene_name",
    "safety_guard",
    "max_crash_retries",
    "on_job_error",
)


def encode_quick_config(payload: Dict[str, Any]) -> str:
    """Encode Colab render configuration into a compact single-line BRS1: token."""
    cleaned: Dict[str, Any] = {}
    for key in _QUICK_CONFIG_KEYS:
        if key not in payload:
            continue
        val = payload[key]
        if val is None or val == "":
            continue
        cleaned[key] = val
    raw_json = json.dumps(cleaned, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw_json).decode("ascii").rstrip("=")
    return f"BRS1:{encoded}"


def decode_quick_config(token: str) -> Dict[str, Any]:
    """Decode a BRS1: quick-config token back into normalized Colab config fields."""
    s = (token or "").strip()
    if not s.startswith("BRS1:"):
        raise ValueError("Format QUICK_CONFIG tidak valid: harus diawali dengan 'BRS1:'.")
    b64 = s[5:].strip()
    if not b64:
        raise ValueError("QUICK_CONFIG kosong setelah prefix 'BRS1:'.")
    pad = "=" * (-len(b64) % 4)
    try:
        raw_bytes = base64.urlsafe_b64decode((b64 + pad).encode("ascii"))
        obj = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Gagal membaca kode QUICK_CONFIG: {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("Data QUICK_CONFIG harus berupa objek JSON (dictionary).")
    return {k: obj[k] for k in _QUICK_CONFIG_KEYS if k in obj}

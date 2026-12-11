from __future__ import annotations

import ctypes
import glob
import gzip
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


_SUBPROC_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_INSPECT_CACHE: Dict[Tuple[str, float, int, str, str], Dict[str, Any]] = {}
_LAST_CPU_TIMES: Optional[Tuple[int, int]] = None


def compare_blend_version(blend_ver: Tuple[int, int], blender_ver: Tuple[int, int]) -> int:
    """Compare (major, minor) strictly as integer tuples: 1 if blend > blender, -1 if <, 0 if ==."""
    b_tup = (int(blend_ver[0]), int(blend_ver[1]))
    e_tup = (int(blender_ver[0]), int(blender_ver[1]))
    if b_tup > e_tup:
        return 1
    if b_tup < e_tup:
        return -1
    return 0


def is_colab() -> bool:
    if os.environ.get("COLAB_RELEASE_TAG") or os.environ.get("COLAB_GPU"):
        return True
    try:
        return (
            importlib.util.find_spec("google") is not None
            and importlib.util.find_spec("google.colab") is not None
        )
    except (ImportError, AttributeError, ValueError):
        return False


def detect_gpu() -> Dict[str, Any]:
    """Inspect NVIDIA GPU via nvidia-smi safely (no shell invocation)."""
    exe = shutil.which("nvidia-smi")
    if not exe and platform.system() == "Windows":
        cand = r"C:\Windows\System32\nvidia-smi.exe"
        if os.path.isfile(cand):
            exe = cand
    if not exe:
        return {
            "has_gpu": False,
            "gpu_name": "NONE (CPU)",
            "memory_total": "0 MiB",
            "driver_version": 0.0,
            "is_blackwell": False,
            "tier": "CPU_ONLY",
            "warning": "No NVIDIA GPU detected. Local render can only use CPU (--allow-cpu) or offload to Google Colab GPU.",
        }

    try:
        res = subprocess.run(
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_SUBPROC_FLAGS,
        )
        raw = (res.stdout or "").strip()
        if res.returncode != 0 or not raw:
            raise RuntimeError(res.stderr or "nvidia-smi returned empty output")
    except Exception as e:
        return {
            "has_gpu": False,
            "gpu_name": "UNKNOWN",
            "memory_total": "0 MiB",
            "driver_version": 0.0,
            "is_blackwell": False,
            "tier": "CPU_ONLY",
            "warning": f"Failed to read NVIDIA GPU status ({e}).",
        }

    first_line = raw.splitlines()[0]
    parts = [p.strip() for p in first_line.split(",")]
    gpu_name = parts[0] if parts else "UNKNOWN"
    mem_total = parts[1] if len(parts) > 1 else "UNKNOWN"
    drv_str = parts[-1] if parts else "0"
    m_d = re.match(r"(\d+(?:\.\d+)?)", drv_str)
    driver_ver = float(m_d.group(1)) if m_d else 0.0
    upper = gpu_name.upper()
    is_blackwell = any(k in upper for k in ("BLACKWELL", "PRO 6000", "RTX 50", "B200", "B100", "GB20"))

    warning = None
    if is_blackwell or "G4" in upper:
        tier = "S"
    elif "L4" in upper:
        tier = "A"
    elif "T4" in upper:
        tier = "B"
    elif "A100" in upper or "V100" in upper:
        tier = "WARN_NO_RT_CORES"
        warning = (
            f"GPU {gpu_name} lacks dedicated raytracing RT Cores for Blender Cycles. "
            "Switch runtime to G4 (fastest), L4, or T4 if available."
        )
    else:
        tier = "LOCAL_GPU"

    return {
        "has_gpu": True,
        "gpu_name": gpu_name,
        "memory_total": mem_total,
        "driver_version": driver_ver,
        "is_blackwell": is_blackwell,
        "tier": tier,
        "warning": warning,
    }


def _read_blend_header(blend_path: str) -> bytes:
    with open(blend_path, "rb") as fh:
        magic = fh.read(64)
    if magic.startswith(b"BLENDER"):
        return magic
    if magic[:2] == b"\x1f\x8b":
        with gzip.open(blend_path, "rb") as gz:
            return gz.read(64)
    if magic[:4] == b"\x28\xb5\x2f\xfd":
        try:
            from compression import zstd  # type: ignore

            with open(blend_path, "rb") as fh:
                dc = zstd.ZstdDecompressor()
                return dc.decompress(fh.read(65536), max_output_size=256)[:64]
        except Exception:
            pass
        try:
            import zstandard  # type: ignore

            with open(blend_path, "rb") as fh:
                dctx = zstandard.ZstdDecompressor()
                with dctx.stream_reader(fh) as reader:
                    return reader.read(64)
        except Exception:
            pass
        zstd_bin = shutil.which("zstd")
        if zstd_bin:
            proc = subprocess.Popen(
                [zstd_bin, "-dc", blend_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=_SUBPROC_FLAGS,
            )
            try:
                hdr = proc.stdout.read(64) if proc.stdout else b""
            finally:
                proc.kill()
                proc.wait()
            if hdr:
                return hdr
    return magic


def detect_blend_version(blend_path: str) -> Tuple[int, int]:
    """Read raw, gzip, or zstd .blend header and return (major, minor)."""
    hdr = _read_blend_header(blend_path)
    ascii_hdr = hdr[:32].decode("ascii", errors="ignore")
    m_v = re.search(r"BLENDER.*?v(\d{3,4})", ascii_hdr)
    if not m_v:
        return (5, 3)
    ver = m_v.group(1)
    if len(ver) == 4:
        return int(ver[:2]), int(ver[2:])
    return int(ver[0]), int(ver[1:])


def _probe_blender_version(exe_path: str) -> Optional[Tuple[int, int, int, str]]:
    try:
        res = subprocess.run([exe_path, "--version"], capture_output=True, text=True, timeout=15, creationflags=_SUBPROC_FLAGS)
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        m = re.search(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?", out)
        if m:
            maj, mn, pat = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
            return maj, mn, pat, f"{maj}.{mn}.{pat}"
    except Exception:
        pass
    return None


def probe_blender_executable(exe_path: str) -> Optional[Dict[str, Any]]:
    """Validate and inspect a Blender binary path."""
    if not exe_path:
        return None
    norm = os.path.abspath(os.path.expanduser(exe_path.strip()))
    if not os.path.isfile(norm):
        return None
    ver = _probe_blender_version(norm)
    if not ver:
        return None
    maj, mn, pat, ver_str = ver
    return {
        "path": norm,
        "major": maj,
        "minor": mn,
        "patch": pat,
        "version": ver_str,
        "maj_min": f"{maj}.{mn}",
    }


def find_local_blenders(explicit_bin: Optional[str] = None) -> List[Dict[str, Any]]:
    """Find installed Blender executables on Windows, macOS, or Linux."""
    candidates: List[str] = []
    if explicit_bin:
        candidates.append(explicit_bin)
    env_bin = os.environ.get("BLENDER_BIN")
    if env_bin:
        candidates.append(env_bin)

    which_bin = shutil.which("blender")
    if which_bin:
        candidates.append(which_bin)

    sys_name = platform.system()
    if sys_name == "Windows":
        for pat in (
            r"C:\Program Files\Blender Foundation\Blender *\blender.exe",
            r"D:\Program Files\Blender Foundation\Blender *\blender.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Blender Foundation\Blender *\blender.exe"),
        ):
            candidates.extend(sorted(glob.glob(pat)))
    elif sys_name == "Darwin":
        candidates.extend(sorted(glob.glob("/Applications/Blender*.app/Contents/MacOS/Blender")))
    else:
        candidates.extend(sorted(glob.glob("/opt/blender*/blender")))
        candidates.extend(sorted(glob.glob("/usr/local/bin/blender*")))

    seen = set()
    found: List[Dict[str, Any]] = []
    for cand in candidates:
        if not cand:
            continue
        norm = os.path.normcase(os.path.abspath(cand))
        if norm in seen or not os.path.isfile(cand):
            continue
        seen.add(norm)
        ver = _probe_blender_version(cand)
        if ver:
            maj, mn, pat, ver_str = ver
            found.append(
                {
                    "path": os.path.abspath(cand),
                    "major": maj,
                    "minor": mn,
                    "patch": pat,
                    "version": ver_str,
                    "maj_min": f"{maj}.{mn}",
                }
            )
    found.sort(key=lambda b: (b["major"], b["minor"], b["patch"]), reverse=True)
    return found


def _default_blender_config_root() -> str:
    sys_name = platform.system()
    if sys_name == "Windows":
        base = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
        return os.path.join(base, "Blender Foundation", "Blender")
    if sys_name == "Darwin":
        return os.path.expanduser("~/Library/Application Support/Blender")
    return os.path.expanduser("~/.config/blender")


def list_managed_blenders(
    custom_paths: Optional[List[str]] = None,
    config_root: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Combine auto-detected and user-added Blender installs with add-on install status."""
    cfg_root = os.path.abspath(os.path.expanduser(config_root or _default_blender_config_root()))
    detected = find_local_blenders()
    auto_norms = {os.path.normcase(b["path"]) for b in detected}
    merged: List[Dict[str, Any]] = []
    seen = set()

    for b in detected:
        nc = os.path.normcase(b["path"])
        seen.add(nc)
        addon_p = os.path.join(cfg_root, b["maj_min"], "scripts", "addons", "send_to_render_studio.py")
        merged.append({**b, "is_custom": False, "exists": True, "addon_installed": os.path.isfile(addon_p)})

    for raw in custom_paths or []:
        p = str(raw or "").strip()
        if not p:
            continue
        abs_p = os.path.abspath(os.path.expanduser(p))
        nc = os.path.normcase(abs_p)
        if nc in seen:
            continue
        seen.add(nc)
        probed = probe_blender_executable(abs_p)
        if probed:
            addon_p = os.path.join(cfg_root, probed["maj_min"], "scripts", "addons", "send_to_render_studio.py")
            merged.append(
                {
                    **probed,
                    "is_custom": nc not in auto_norms,
                    "exists": True,
                    "addon_installed": os.path.isfile(addon_p),
                }
            )
        else:
            merged.append(
                {
                    "path": abs_p,
                    "major": 0,
                    "minor": 0,
                    "patch": 0,
                    "version": "Missing",
                    "maj_min": "",
                    "is_custom": True,
                    "exists": False,
                    "addon_installed": False,
                }
            )

    merged.sort(key=lambda b: (b["exists"], b["major"], b["minor"], b["patch"]), reverse=True)
    return merged


def select_local_blender(
    target_maj: int,
    target_min: int,
    explicit_bin: Optional[str] = None,
    gpu_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Select the best matching local Blender binary and report strict compatibility warnings."""
    blenders = find_local_blenders(explicit_bin=explicit_bin)
    if not blenders:
        raise FileNotFoundError(
            "No local Blender installation found on this PC. Install Blender or switch to Google Colab GPU."
        )

    if explicit_bin:
        chosen = blenders[0]
    else:
        exact = [b for b in blenders if b["major"] == target_maj and b["minor"] == target_min]
        same_major = [b for b in blenders if b["major"] == target_maj]
        chosen = exact[0] if exact else (same_major[0] if same_major else blenders[0])

    warnings: List[str] = []
    cmp_v = compare_blend_version((target_maj, target_min), (chosen["major"], chosen["minor"]))
    if cmp_v > 0:
        warnings.append(
            f"Scene was created in a newer Blender ({target_maj}.{target_min}) than selected Blender ({chosen['version']}); this may cause compatibility issues."
        )
    elif cmp_v < 0:
        warnings.append(
            f"Scene was saved in Blender {target_maj}.{target_min}, running with Blender {chosen['version']}."
        )

    g = gpu_info if gpu_info is not None else detect_gpu()
    if g.get("has_gpu") and chosen["major"] >= 5 and chosen["minor"] >= 3 and g.get("driver_version", 0.0) < 580.0:
        warnings.append(
            f"NVIDIA driver ({g['driver_version']}) is older than Blender 5.3 CUDA/OptiX requirement (>= 580). "
            "Local GPU rendering may fail unless you update the driver, switch to Blender 5.2 / CPU mode, or render on Google Colab GPU."
        )

    return {
        "binary": chosen["path"],
        "version": chosen["version"],
        "major": chosen["major"],
        "minor": chosen["minor"],
        "warnings": warnings,
    }


def _audit_script_path() -> str:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = os.path.join(meipass, "render_studio", "blender_scripts", "audit_scene.py")
        if os.path.isfile(bundled):
            return bundled
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_scripts", "audit_scene.py")


def inspect_blend_file(
    blend_path: str,
    blender_bin: Optional[str] = None,
    scene_name: str = "",
    force_reload: bool = False,
) -> Dict[str, Any]:
    """Fast auto-inspection of a .blend file (cached by mtime+size) returning scenes, cameras, view layers, frames & warnings."""
    abs_p = os.path.abspath(os.path.expanduser(blend_path))
    if not os.path.isfile(abs_p):
        raise FileNotFoundError(f".blend file not found: {abs_p}")

    st = os.stat(abs_p)
    b_maj, b_min = detect_blend_version(abs_p)
    req_bin = (blender_bin or "").strip()
    cache_key = (os.path.normcase(abs_p), round(st.st_mtime, 4), int(st.st_size), scene_name.strip(), req_bin)
    if not force_reload and cache_key in _INSPECT_CACHE:
        return dict(_INSPECT_CACHE[cache_key])

    selected: Optional[Dict[str, Any]] = None
    try:
        selected = select_local_blender(b_maj, b_min, explicit_bin=req_bin or None)
    except FileNotFoundError:
        selected = None

    if selected is None:
        res: Dict[str, Any] = {
            "ok": True,
            "inspected_via": "header_only",
            "path": abs_p,
            "filename": os.path.basename(abs_p),
            "size_bytes": int(st.st_size),
            "blend_version": f"{b_maj}.{b_min}",
            "blend_version_tuple": [b_maj, b_min],
            "blender_used": "",
            "scene_name": scene_name.strip() or "Scene",
            "available_scenes": [],
            "scenes_detail": {},
            "cameras": [],
            "view_layers": [],
            "active_view_layer": "",
            "render_engine": "CYCLES",
            "frame_start": 1,
            "frame_end": 250,
            "frame_step": 1,
            "resolution_x": 1920,
            "resolution_y": 1080,
            "resolution_percentage": 100,
            "cycles_samples": 128,
            "eevee_samples": 64,
            "file_format": "PNG",
            "use_file_output": True,
            "file_output_disabled": False,
            "output_filepath": "",
            "warnings": [],
        }
        _INSPECT_CACHE[cache_key] = dict(res)
        return res

    bbin = selected["binary"]
    warnings: List[str] = list(selected["warnings"])
    with tempfile.TemporaryDirectory(prefix="rak_inspect_") as tmp:
        audit_p = os.path.join(tmp, "inspect_audit.json")
        env = dict(os.environ, RENDER_STUDIO_AUDIT_OUT=audit_p, RENDER_STUDIO_SCENE_NAME=scene_name.strip())
        proc = subprocess.run(
            [
                bbin,
                "-b",
                "--enable-autoexec",
                abs_p,
                "--python-exit-code",
                "1",
                "--python",
                _audit_script_path(),
            ],
            capture_output=True,
            text=True,
            timeout=45,
            env=env,
            creationflags=_SUBPROC_FLAGS,
        )
        if proc.returncode != 0 or not os.path.isfile(audit_p):
            err_tail = ((proc.stderr or "") + "\n" + (proc.stdout or ""))[-400:].strip()
            raise RuntimeError(f"Blender failed to inspect scene: {err_tail}")
        with open(audit_p, "r", encoding="utf-8") as fh:
            audit = json.load(fh)

    use_file_out = bool(audit.get("use_file_output", True))
    comp_out_nodes = audit.get("compositor_output_file_nodes") or []
    file_output_disabled = (not use_file_out) and (len(comp_out_nodes) == 0)
    if file_output_disabled:
        warnings.append(
            "Main Output in Blender 5.2+ is disabled in this .blend and there is no File Output node. "
            "rak-render will automatically re-enable Output when rendering so no empty session occurs."
        )
    if audit.get("missing_images"):
        warnings.append(f"{len(audit['missing_images'])} missing external image texture(s) detected (Pack All before Colab).")
    if audit.get("missing_libraries"):
        warnings.append(f"{len(audit['missing_libraries'])} missing linked library file(s) detected.")
    if audit.get("compositor_undefined_nodes"):
        warnings.append(f"{len(audit['compositor_undefined_nodes'])} undefined compositor node(s) detected.")

    bv_tup = audit.get("blend_file_version") or [b_maj, b_min, 0]
    res = {
        "ok": True,
        "inspected_via": "blender",
        "path": abs_p,
        "filename": os.path.basename(abs_p),
        "size_bytes": int(st.st_size),
        "blend_version": f"{bv_tup[0]}.{bv_tup[1]}",
        "blend_version_tuple": [int(bv_tup[0]), int(bv_tup[1])],
        "blender_used": selected["version"],
        "blender_bin_used": bbin,
        "scene_name": audit.get("scene_name") or "Scene",
        "available_scenes": audit.get("available_scenes") or [],
        "scenes_detail": audit.get("scenes_detail") or {},
        "cameras": audit.get("cameras") or [],
        "view_layers": audit.get("view_layers") or [],
        "active_view_layer": audit.get("active_view_layer") or "",
        "render_engine": audit.get("render_engine") or "CYCLES",
        "frame_start": int(audit.get("frame_start", 1)),
        "frame_end": int(audit.get("frame_end", 1)),
        "frame_step": max(1, int(audit.get("frame_step", 1))),
        "resolution_x": int(audit.get("resolution_x", 1920)),
        "resolution_y": int(audit.get("resolution_y", 1080)),
        "resolution_percentage": int(audit.get("resolution_percentage", 100)),
        "cycles_samples": int(audit.get("cycles_samples", 128)),
        "eevee_samples": int(audit.get("eevee_samples", 64)),
        "file_format": audit.get("file_format") or "PNG",
        "use_file_output": use_file_out,
        "file_output_disabled": file_output_disabled,
        "output_filepath": audit.get("output_filepath") or "",
        "warnings": warnings,
    }
    _INSPECT_CACHE[cache_key] = dict(res)
    return res


def resolve_colab_blender(maj: int, mn: int, gpu_info: Dict[str, Any], cache_root: str = "/content") -> Tuple[str, bool]:
    """Download & cache headless Linux Blender build in Colab matching .blend + GPU driver."""
    tmaj, tmn = maj, mn
    if gpu_info.get("is_blackwell") and (tmaj < 4 or (tmaj == 4 and tmn < 4)):
        tmaj, tmn = 4, 5
    if tmaj == 5 and tmn >= 3 and float(gpu_info.get("driver_version", 0.0)) < 580.0:
        tmaj, tmn = 5, 2

    branch_dir, prefix = f"Blender{tmaj}.{tmn}", f"{tmaj}.{tmn}"
    idx_url = f"https://download.blender.org/release/{branch_dir}/"
    dl_url = idx_url + f"blender-{tmaj}.{tmn}.0-linux-x64.tar.xz"
    try:
        req = urllib.request.Request(idx_url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")
        matches = sorted(set(re.findall(rf"blender-{re.escape(prefix)}\.\d+-linux-x64\.tar\.xz", html)))
        if matches:
            dl_url = idx_url + matches[-1]
    except Exception as e:
        print(f"WARN_RELEASE_INDEX={e}", flush=True)

    bdir = os.path.join(cache_root, f"blender_{tmaj}_{tmn}")
    bbin = os.path.join(bdir, "blender")
    marker = os.path.join(bdir, ".url")
    already = False
    if os.path.isfile(bbin) and os.path.isfile(marker):
        with open(marker, "r", encoding="utf-8") as fh:
            already = fh.read().strip() == dl_url
    if not already:
        tar_p = os.path.join(cache_root, f"blender_{tmaj}_{tmn}.tar.xz")
        subprocess.run(["wget", "-q", "--tries=5", "--retry-connrefused", "-O", tar_p, dl_url], check=True)
        shutil.rmtree(bdir, ignore_errors=True)
        os.makedirs(bdir, exist_ok=True)
        subprocess.run(["tar", "-xf", tar_p, "-C", bdir, "--strip-components=1"], check=True)
        if os.path.isfile(tar_p):
            os.remove(tar_p)
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(dl_url)
    return bbin, not already


def find_ffmpeg() -> Optional[str]:
    return shutil.which("ffmpeg")


def find_ffprobe() -> Optional[str]:
    return shutil.which("ffprobe")


def run_doctor(credentials_dir: Optional[str] = None) -> Dict[str, Any]:
    """Return full diagnostic report of this computer's render readiness."""
    cred_dir = os.path.expanduser(credentials_dir or "~/.blender-render-studio")
    gpu = detect_gpu()
    blenders = find_local_blenders()
    ffmpeg_bin = find_ffmpeg()
    has_gapi = importlib.util.find_spec("googleapiclient") is not None
    has_oauth = importlib.util.find_spec("google_auth_oauthlib") is not None
    token_path = os.path.join(cred_dir, "token.json")
    secret_path = os.path.join(cred_dir, "client_secret.json")

    notes: List[str] = []
    if not blenders:
        notes.append("No local Blender found — use Google Colab GPU mode (no local Blender install required).")
    elif gpu.get("has_gpu"):
        for b in blenders:
            if b["major"] >= 5 and b["minor"] >= 3 and gpu.get("driver_version", 0.0) < 580.0:
                notes.append(
                    f"Blender {b['version']} detected, but NVIDIA driver ({gpu['driver_version']}) < 580: "
                    "for local GPU use Blender 5.2 / update driver, or render fast on Google Colab GPU."
                )
    if not ffmpeg_bin:
        notes.append("FFmpeg not found in PATH — automatic PNG -> MP4 encoding requires FFmpeg.")
    if not has_gapi:
        notes.append(
            "Optional local Google Drive API library not installed. Use Google Drive Desktop folders (G:\\My Drive\\... / H:\\My Drive\\...) or Google Colab."
        )

    return {
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "is_colab": is_colab(),
        "gpu": gpu,
        "blenders": blenders,
        "ffmpeg": ffmpeg_bin,
        "ffprobe": find_ffprobe(),
        "local_gdrive_api_installed": has_gapi and has_oauth,
        "local_gdrive_token_ready": os.path.isfile(token_path),
        "local_gdrive_client_secret_present": os.path.isfile(secret_path),
        "credentials_dir": cred_dir,
        "notes": notes,
    }


def _sample_cpu_percent() -> Optional[float]:
    global _LAST_CPU_TIMES
    sys_name = platform.system()
    try:
        if sys_name == "Windows":
            class FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]

            def _ft_int(ft: FILETIME) -> int:
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

            def _read_win() -> Tuple[int, int]:
                idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))  # type: ignore[attr-defined]
                idle_v = _ft_int(idle)
                tot_v = _ft_int(kernel) + _ft_int(user)
                return idle_v, tot_v

            if _LAST_CPU_TIMES is None:
                _LAST_CPU_TIMES = _read_win()
                time.sleep(0.05)
            cur = _read_win()
            d_idle = max(0, cur[0] - _LAST_CPU_TIMES[0])
            d_tot = max(0, cur[1] - _LAST_CPU_TIMES[1])
            _LAST_CPU_TIMES = cur
            if d_tot > 0:
                return round(max(0.0, min(100.0, (1.0 - (d_idle / d_tot)) * 100.0)), 1)
        elif sys_name == "Linux" and os.path.isfile("/proc/stat"):
            def _read_linux() -> Tuple[int, int]:
                with open("/proc/stat", "r", encoding="utf-8") as fh:
                    parts = fh.readline().split()[1:]
                vals = [int(x) for x in parts[:8]]
                idle_v = vals[3] + (vals[4] if len(vals) > 4 else 0)
                return idle_v, sum(vals)

            if _LAST_CPU_TIMES is None:
                _LAST_CPU_TIMES = _read_linux()
                time.sleep(0.05)
            cur = _read_linux()
            d_idle = max(0, cur[0] - _LAST_CPU_TIMES[0])
            d_tot = max(0, cur[1] - _LAST_CPU_TIMES[1])
            _LAST_CPU_TIMES = cur
            if d_tot > 0:
                return round(max(0.0, min(100.0, (1.0 - (d_idle / d_tot)) * 100.0)), 1)
    except Exception:
        pass
    return None


def _get_system_ram_gb() -> Tuple[Optional[float], Optional[float]]:
    sys_name = platform.system()
    try:
        if sys_name == "Windows":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                total_gb = round(stat.ullTotalPhys / (1024**3), 2)
                used_gb = round((stat.ullTotalPhys - stat.ullAvailPhys) / (1024**3), 2)
                return used_gb, total_gb
        elif sys_name == "Linux" and os.path.isfile("/proc/meminfo"):
            info: Dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        nums = re.findall(r"\d+", v)
                        if nums:
                            info[k.strip()] = int(nums[0])
            tot_kb = info.get("MemTotal", 0)
            avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
            if tot_kb > 0:
                return round((tot_kb - avail_kb) / (1024**2), 2), round(tot_kb / (1024**2), 2)
    except Exception:
        pass
    return None, None


def get_live_hardware_stats() -> Dict[str, Any]:
    """Read live CPU %, RAM, GPU %, VRAM, and temp safely with zero third-party deps."""
    ram_used_gb, ram_total_gb = _get_system_ram_gb()
    out: Dict[str, Any] = {
        "cpu_util_pct": _sample_cpu_percent(),
        "has_gpu": False,
        "gpu_name": "NONE",
        "gpu_util_pct": None,
        "vram_used_mib": None,
        "vram_total_mib": None,
        "gpu_temp_c": None,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
    }
    exe = shutil.which("nvidia-smi")
    if not exe and platform.system() == "Windows":
        cand = r"C:\Windows\System32\nvidia-smi.exe"
        if os.path.isfile(cand):
            exe = cand
    if not exe:
        return out

    try:
        res = subprocess.run(
            [
                exe,
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=_SUBPROC_FLAGS,
        )
        raw = (res.stdout or "").strip()
        if res.returncode == 0 and raw:
            parts = [p.strip() for p in raw.splitlines()[0].split(",")]
            out["has_gpu"] = True
            out["gpu_name"] = parts[0] if len(parts) > 0 else "NVIDIA GPU"

            def _num(idx: int) -> Optional[float]:
                if idx >= len(parts):
                    return None
                try:
                    return float(parts[idx])
                except Exception:
                    return None

            out["gpu_util_pct"] = _num(1)
            out["vram_used_mib"] = _num(2)
            out["vram_total_mib"] = _num(3)
            out["gpu_temp_c"] = _num(4)
    except Exception:
        pass
    return out


def scan_blend_folder(folder_path: str, recursive: bool = False) -> List[str]:
    """Return sorted .blend files inside a folder (excluding .blend1/.blend2 backups)."""
    root = os.path.abspath(os.path.expanduser(folder_path))
    if not os.path.isdir(root):
        raise FileNotFoundError(f"Folder not found: {root}")
    found: List[str] = []
    if recursive:
        for rdir, _, files in os.walk(root):
            for fn in files:
                if fn.lower().endswith(".blend"):
                    found.append(os.path.join(rdir, fn))
    else:
        for entry in os.scandir(root):
            if entry.is_file() and entry.name.lower().endswith(".blend"):
                found.append(entry.path)
    return sorted(found, key=lambda p: p.lower())


def execute_post_render_action(action: str, dry_run: bool = False) -> str:
    """Execute or return OS post-render command ('none', 'sleep', 'hibernate', 'shutdown')."""
    act = (action or "none").strip().lower()
    if act not in ("none", "sleep", "hibernate", "shutdown"):
        raise ValueError(f"Unknown post-render action: {action!r}")
    if act == "none":
        return ""

    sys_name = platform.system()
    cmd: List[str]
    if sys_name == "Windows":
        if act == "shutdown":
            cmd = ["shutdown", "/s", "/t", "60"]
        elif act == "hibernate":
            cmd = ["shutdown", "/h"]
        else:
            cmd = ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
    elif sys_name == "Darwin":
        if act == "shutdown":
            cmd = ["osascript", "-e", 'tell app "System Events" to shut down']
        else:
            cmd = ["pmset", "sleepnow"]
    else:
        if act == "shutdown":
            cmd = ["systemctl", "poweroff"]
        elif act == "hibernate":
            cmd = ["systemctl", "hibernate"]
        else:
            cmd = ["systemctl", "suspend"]

    cmd_str = " ".join(cmd)
    if not dry_run:
        subprocess.Popen(cmd, creationflags=_SUBPROC_FLAGS)
    return cmd_str


def find_addon_source_path() -> Optional[str]:
    """Locate send_to_render_studio.py in frozen bundle or source repository."""
    meipass = getattr(sys, "_MEIPASS", None)
    candidates: List[str] = []
    if meipass:
        candidates.append(os.path.join(meipass, "blender_addon", "send_to_render_studio.py"))
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(repo_root, "blender_addon", "send_to_render_studio.py"))
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return None


def install_blender_addon_to_local_blenders(
    addon_src_path: Optional[str] = None,
    config_root: Optional[str] = None,
    target_versions: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Copy send_to_render_studio.py into detected or selected Blender user addon directories."""
    src = addon_src_path or find_addon_source_path()
    if not src or not os.path.isfile(src):
        raise FileNotFoundError("Add-on file 'send_to_render_studio.py' not found.")

    cfg_root = os.path.abspath(os.path.expanduser(config_root or _default_blender_config_root()))
    versions: List[str] = []

    if target_versions:
        versions = [str(v).strip() for v in target_versions if re.fullmatch(r"\d+\.\d+", str(v).strip())]
    else:
        if os.path.isdir(cfg_root):
            for entry in os.scandir(cfg_root):
                if entry.is_dir() and re.fullmatch(r"\d+\.\d+", entry.name):
                    versions.append(entry.name)

        if config_root is None or not versions:
            for bl in find_local_blenders():
                ver = str(bl.get("version") or "")
                m = re.match(r"(\d+\.\d+)", ver)
                if m and m.group(1) not in versions:
                    versions.append(m.group(1))

    versions = sorted(set(versions), key=lambda v: [int(x) for x in v.split(".")], reverse=True)
    if not versions:
        raise FileNotFoundError(
            "No local Blender installation detected on this PC. Install Blender first or install "
            f"'{src}' manually via Edit -> Preferences -> Add-ons."
        )

    installed: List[str] = []
    for ver in versions:
        addon_dir = os.path.join(cfg_root, ver, "scripts", "addons")
        os.makedirs(addon_dir, exist_ok=True)
        dst = os.path.join(addon_dir, "send_to_render_studio.py")
        shutil.copy2(src, dst)
        installed.append(dst)

    ver_str = ", ".join(versions)
    return {
        "ok": True,
        "installed": installed,
        "versions": versions,
        "message": (
            f"Add-on installed for Blender {ver_str}! "
            "Restart open Blender instances, then go to Edit -> Preferences -> Add-ons and enable 'rak-render Bridge'."
        ),
    }

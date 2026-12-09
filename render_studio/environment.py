from __future__ import annotations

import ctypes
import glob
import gzip
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


_SUBPROC_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
            "warning": "GPU NVIDIA tidak ditemukan. Render di PC hanya bisa memakai CPU (--allow-cpu) atau kirim ke Google Colab GPU.",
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
            "warning": f"Gagal membaca status GPU NVIDIA ({e}).",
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
            f"GPU {gpu_name} tidak punya RT Cores khusus raytracing Blender (CU mahal untuk Cycles). "
            "Sebaiknya ganti runtime ke G4 (paling ngebut), L4, atau T4."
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
        # 1) Python 3.14 built-in compression.zstd
        try:
            from compression import zstd  # type: ignore

            with open(blend_path, "rb") as fh:
                dc = zstd.ZstdDecompressor()
                return dc.decompress(fh.read(65536), max_output_size=256)[:64]
        except Exception:
            pass
        # 2) Optional third-party zstandard
        try:
            import zstandard  # type: ignore

            with open(blend_path, "rb") as fh:
                dctx = zstandard.ZstdDecompressor()
                with dctx.stream_reader(fh) as reader:
                    return reader.read(64)
        except Exception:
            pass
        # 3) zstd CLI fallback (always installed in Colab/Linux)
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
                }
            )
    found.sort(key=lambda b: (b["major"], b["minor"], b["patch"]), reverse=True)
    return found


def select_local_blender(
    target_maj: int,
    target_min: int,
    explicit_bin: Optional[str] = None,
    gpu_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Select the best matching local Blender binary and report compatibility warnings."""
    blenders = find_local_blenders(explicit_bin=explicit_bin)
    if not blenders:
        raise FileNotFoundError(
            "Blender tidak ditemukan di PC ini. Install Blender terlebih dahulu, atau render pakai Google Colab GPU."
        )

    if explicit_bin:
        chosen = blenders[0]
    else:
        exact = [b for b in blenders if b["major"] == target_maj and b["minor"] == target_min]
        same_major = [b for b in blenders if b["major"] == target_maj]
        chosen = exact[0] if exact else (same_major[0] if same_major else blenders[0])

    warnings: List[str] = []
    if (chosen["major"], chosen["minor"]) != (target_maj, target_min):
        warnings.append(
            f"File .blend dibuat di Blender {target_maj}.{target_min}, sedangkan yang dipakai Blender {chosen['version']}."
        )

    g = gpu_info if gpu_info is not None else detect_gpu()
    if g.get("has_gpu") and chosen["major"] >= 5 and chosen["minor"] >= 3 and g.get("driver_version", 0.0) < 580.0:
        warnings.append(
            f"Driver NVIDIA PC ini ({g['driver_version']}) lebih lama dari syarat minimal CUDA/OptiX Blender 5.3 (>= 580). "
            "Render GPU lokal bisa gagal kecuali update driver, pakai mode CPU (--allow-cpu), atau render lewat Google Colab GPU."
        )

    return {
        "binary": chosen["path"],
        "version": chosen["version"],
        "major": chosen["major"],
        "minor": chosen["minor"],
        "warnings": warnings,
    }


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
        notes.append("Blender lokal tidak terdeteksi — pakai mode Google Colab GPU (tanpa install apa pun di PC ini).")
    elif gpu.get("has_gpu"):
        for b in blenders:
            if b["major"] >= 5 and b["minor"] >= 3 and gpu.get("driver_version", 0.0) < 580.0:
                notes.append(
                    f"Blender {b['version']} ada di PC, tapi driver NVIDIA ({gpu['driver_version']}) < 580: "
                    "untuk GPU lokal pakai Blender 5.2 / update driver, atau render cepat di Google Colab GPU."
                )
    if not ffmpeg_bin:
        notes.append("FFmpeg belum ada di PATH — penggabungan PNG -> MP4 otomatis hanya aktif jika FFmpeg tersedia.")
    if not has_gapi:
        notes.append(
            "Library Google Drive API lokal belum terpasang (opsional). Untuk I/O Drive dari PC: bisa pakai folder Google Drive Desktop (G:\\My Drive\\... / H:\\My Drive\\...), atau pakai Google Colab."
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
    """Read live GPU %, VRAM, temp and system RAM safely with zero third-party deps."""
    ram_used_gb, ram_total_gb = _get_system_ram_gb()
    out: Dict[str, Any] = {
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
        raise FileNotFoundError(f"Folder tidak ditemukan: {root}")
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
        raise ValueError(f"Post-render action tidak dikenal: {action!r}")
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


def _default_blender_config_root() -> str:
    sys_name = platform.system()
    if sys_name == "Windows":
        base = os.environ.get("APPDATA") or os.path.expanduser(r"~\AppData\Roaming")
        return os.path.join(base, "Blender Foundation", "Blender")
    if sys_name == "Darwin":
        return os.path.expanduser("~/Library/Application Support/Blender")
    return os.path.expanduser("~/.config/blender")


def install_blender_addon_to_local_blenders(
    addon_src_path: Optional[str] = None,
    config_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Copy send_to_render_studio.py into detected local Blender user addon directories."""
    src = addon_src_path or find_addon_source_path()
    if not src or not os.path.isfile(src):
        raise FileNotFoundError("File add-on 'send_to_render_studio.py' tidak ditemukan.")

    cfg_root = os.path.abspath(os.path.expanduser(config_root or _default_blender_config_root()))
    versions: List[str] = []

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
            "Blender lokal belum ditemukan di PC ini. Install Blender terlebih dahulu atau pasang file "
            f"'{src}' secara manual via Edit -> Preferences -> Add-ons."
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
            f"Add-on berhasil dipasang ke Blender {ver_str}! "
            "Buka Blender -> Edit -> Preferences -> Add-ons -> centang 'Render Studio Bridge'."
        ),
    }

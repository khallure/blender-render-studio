from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import __version__


GITHUB_OWNER = "khallure"
GITHUB_REPO = "blender-render-studio"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
_ALLOWED_URL_PREFIXES = (
    "https://github.com/khallure/blender-render-studio/",
    "https://github.com/khallure/rak-render/",
    "https://objects.githubusercontent.com/",
    "https://release-assets.githubusercontent.com/",
)


def parse_semver(version_str: str) -> Tuple[int, int, int]:
    """Parse version string like 'v3.1.0' or '3.1.0-beta' into (major, minor, patch)."""
    cleaned = (version_str or "").strip().lstrip("vV")
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    nums = [int(x) for x in re.findall(r"\d+", core)[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_newer_version(latest: str, current: str) -> bool:
    """Return True when latest semantic version is strictly greater than current."""
    return parse_semver(latest) > parse_semver(current)


def is_trusted_download_url(url: str) -> bool:
    """Ensure installer download URLs belong to this project's GitHub Releases CDN."""
    s = (url or "").strip()
    return any(s.startswith(prefix) for prefix in _ALLOWED_URL_PREFIXES)


def pick_windows_installer_asset(release_json: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Select RakRender-Setup-*.exe (or legacy BlenderRenderStudio-Setup-*.exe) asset from release metadata."""
    assets = release_json.get("assets") or []
    exe_assets = [
        a
        for a in assets
        if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(".exe")
    ]
    for a in exe_assets:
        if str(a.get("name") or "").lower().startswith("rakrender-setup"):
            return a
    for a in exe_assets:
        if str(a.get("name") or "").lower().startswith("blenderrenderstudio-setup"):
            return a
    return exe_assets[0] if exe_assets else None


def _default_fetch_json(url: str, current_ver: str, timeout: float) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"RakRender/{current_ver}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_for_updates(
    current_version: Optional[str] = None,
    fetch_json_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    timeout: float = 6.0,
) -> Dict[str, Any]:
    """Check GitHub Releases latest endpoint cleanly without raising on offline/404."""
    cur = (current_version or __version__).strip().lstrip("vV")
    base_res: Dict[str, Any] = {
        "ok": True,
        "current_version": cur,
        "latest_version": cur,
        "update_available": False,
        "asset_pending": False,
        "download_url": "",
        "asset_name": "",
        "asset_size": 0,
        "release_url": RELEASES_PAGE_URL,
        "notes": "",
        "error": "",
    }

    try:
        rel = (
            fetch_json_fn(LATEST_RELEASE_API)
            if fetch_json_fn is not None
            else _default_fetch_json(LATEST_RELEASE_API, cur, timeout)
        )
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        if code == 404:
            return {**base_res, "error": "No releases published on GitHub yet."}
        return {**base_res, "ok": False, "error": f"Update check failed (HTTP {code})."}
    except Exception as exc:
        return {**base_res, "ok": False, "error": f"Unable to check for updates: {exc}"}

    tag = str(rel.get("tag_name") or rel.get("name") or "").strip()
    latest = tag.lstrip("vV") or cur
    rel_url = str(rel.get("html_url") or RELEASES_PAGE_URL)
    notes = str(rel.get("body") or "")[:500]
    asset = pick_windows_installer_asset(rel)
    newer = is_newer_version(latest, cur)

    if not newer:
        return {
            **base_res,
            "latest_version": latest,
            "release_url": rel_url,
            "notes": notes,
        }

    if not asset:
        return {
            **base_res,
            "latest_version": latest,
            "asset_pending": True,
            "release_url": rel_url,
            "notes": notes,
        }

    dl_url = str(asset.get("browser_download_url") or "").strip()
    if not is_trusted_download_url(dl_url):
        return {
            **base_res,
            "ok": False,
            "latest_version": latest,
            "release_url": rel_url,
            "error": "Update asset URL is not from an official GitHub Releases domain.",
        }

    return {
        **base_res,
        "latest_version": latest,
        "update_available": True,
        "download_url": dl_url,
        "asset_name": str(asset.get("name") or f"RakRender-Setup-{latest}.exe"),
        "asset_size": int(asset.get("size") or 0),
        "release_url": rel_url,
        "notes": notes,
    }


def download_installer(
    download_url: str,
    dest_dir: Optional[str] = None,
    filename: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    min_bytes: int = 1_000_000,
    opener_fn: Optional[Callable[[str], Any]] = None,
) -> str:
    """Download and verify Windows PE installer (.exe) atomically from GitHub Releases."""
    if not is_trusted_download_url(download_url):
        raise ValueError(f"Untrusted download URL: {download_url!r}")

    out_dir = os.path.abspath(dest_dir or tempfile.gettempdir())
    os.makedirs(out_dir, exist_ok=True)
    safe_name = os.path.basename((filename or "").strip() or download_url.split("/")[-1].split("?")[0] or "RakRender-Setup.exe")
    if not safe_name.lower().endswith(".exe"):
        safe_name += ".exe"

    final_path = os.path.join(out_dir, safe_name)
    part_path = final_path + ".part"

    def _default_open(url: str) -> Any:
        req = urllib.request.Request(url, headers={"User-Agent": f"RakRender/{__version__}"})
        return urllib.request.urlopen(req, timeout=60)

    opener = opener_fn or _default_open
    downloaded = 0
    try:
        with opener(download_url) as resp, open(part_path, "wb") as out_fh:
            headers = getattr(resp, "headers", None)
            total = int(headers.get("Content-Length") or 0) if headers is not None else 0
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out_fh.write(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)

        if downloaded < int(min_bytes):
            raise RuntimeError(f"Installer file is too small ({downloaded} B < {min_bytes} B).")
        with open(part_path, "rb") as chk:
            magic = chk.read(2)
        if magic != b"MZ":
            raise RuntimeError("Downloaded file is not a valid Windows executable (.exe).")

        os.replace(part_path, final_path)
        return final_path
    except Exception:
        if os.path.isfile(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise


def launch_installer_update(
    installer_path: str,
    on_exit_cb: Optional[Callable[[], None]] = None,
    dry_run: bool = False,
) -> List[str]:
    """Launch silent Inno Setup upgrade that closes and relaunches the desktop app."""
    abs_exe = os.path.abspath(installer_path)
    if not os.path.isfile(abs_exe):
        raise FileNotFoundError(f"Installer file not found: {abs_exe}")

    cmd = [
        abs_exe,
        "/SILENT",
        "/CLOSEAPPLICATIONS",
        "/FORCECLOSEAPPLICATIONS",
        "/RELAUNCH=1",
    ]
    if dry_run:
        return cmd

    subprocess.Popen(cmd, close_fds=True)
    if on_exit_cb is not None:
        t = threading.Timer(0.6, on_exit_cb)
        t.daemon = True
        t.start()
    return cmd

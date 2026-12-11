from __future__ import annotations

from collections import deque
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import inspect
import json
import mimetypes
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from typing import Any, Callable, Deque, Dict, List, Optional

from . import APP_NAME, COLAB_NOTEBOOK_URL, __version__
from .bridge import (
    detect_drive_roots,
    ensure_bridge_folder,
    load_desktop_settings,
    save_desktop_settings,
    scan_bridge_output_progress,
    stage_jobs_for_colab_bridge,
)
from .cli import build_colab_instructions, generate_batch_script
from .config import (
    GuardConfig,
    JobSpec,
    infer_label_from_input,
    job_from_dict,
    job_to_dict,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, run_queue
from .environment import (
    execute_post_render_action,
    get_live_hardware_stats,
    inspect_blend_file,
    install_blender_addon_to_local_blenders,
    list_managed_blenders,
    probe_blender_executable,
    run_doctor,
    scan_blend_folder,
)
from .notebook_builder import build_notebook
from .notifier import NotifierConfig, RemoteNotifier
from .qr_svg import generate_qr_svg
from .session import SessionStore
from .updater import (
    RELEASES_PAGE_URL,
    check_for_updates,
    download_installer,
    launch_installer_update,
)


_PIN_LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>rak-render — LAN PIN</title>
<link rel="icon" type="image/png" href="/ui/icon-64.png" />
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 20px; min-height: 100vh;
    background: #F5F5F2; color: #151618;
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    display: flex; align-items: center; justify-content: center;
  }
  .box {
    background: #FFFFFF; border: 1px solid #DFDFD8; border-radius: 12px;
    padding: 24px; max-width: 360px; width: 100%;
    box-shadow: 0 12px 32px rgba(21, 22, 24, 0.08);
  }
  .brand {
    display: flex; align-items: center; gap: 8px; margin-bottom: 12px;
  }
  .badge {
    display: inline-block; padding: 3px 9px; border-radius: 999px;
    background: #EFEFE9; border: 1px solid #DFDFD8;
    font-size: 11px; font-weight: 700; letter-spacing: 0.06em; color: #494E58;
  }
  h2 { margin: 0 0 6px 0; font-size: 17px; font-weight: 700; color: #151618; }
  p { margin: 0 0 14px 0; color: #494E58; font-size: 13px; line-height: 1.45; }
  input {
    width: 100%; padding: 10px 12px; border-radius: 8px;
    border: 1px solid #DFDFD8; background: #F5F5F2; color: #151618;
    font-size: 17px; letter-spacing: 5px; text-align: center;
    margin-bottom: 12px; outline: none;
  }
  input:focus { border-color: #1D5EFF; background: #FFFFFF; }
  button {
    width: 100%; padding: 10px 12px; border-radius: 8px; border: 0;
    background: #1D5EFF; color: #FFFFFF; font-weight: 700; font-size: 13px; cursor: pointer;
  }
  button:hover { background: #154EE0; }
  .err {
    background: #FDECEC; border: 1px solid rgba(198, 40, 40, 0.35);
    color: #9E1C1C; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; margin-bottom: 10px;
  }
</style>
</head>
<body>
  <form class="box" method="GET" action="/">
    <div class="brand">
      <img src="/ui/icon-64.png" width="24" height="24" alt="rak-render" style="border-radius:6px" />
      <span class="badge">RAK-RENDER LAN</span>
    </div>
    <h2>rak-render Remote</h2>
    <p>Enter the 4-digit PIN displayed on your desktop screen to access the render queue.</p>
    __ERR__
    <input name="pin" type="password" inputmode="numeric" maxlength="12" placeholder="••••" autofocus required />
    <button type="submit">Open Render Dashboard</button>
  </form>
</body>
</html>
"""

_RELEASE_NOTES_DATA: List[Dict[str, Any]] = [
    {
        "version": "5.0.1",
        "latest": True,
        "sections": [
            {
                "title": "Cleanup & Release Hygiene",
                "tone": "",
                "items": [
                    "Cleaned release notes, internal test/worker labels, and Blender add-on/documentation version metadata to v5.0.1.",
                    "Verified fresh Windows desktop installer package (RakRender-Setup-5.0.1.exe) and full test suite.",
                ],
            },
        ],
    },
    {
        "version": "5.0.0",
        "latest": False,
        "sections": [
            {
                "title": "Swiss Workbench Original Interface (Uizze Design System)",
                "tone": "",
                "items": [
                    "Completely original 2-zone Swiss Workbench layout: persistent Left Control Sidebar (Render Target, Automation & Remote, pinned Dispatch Dock) paired with a spacious Right Shot Queue Stage and Docked Console Footer.",
                    "Daylight Swiss Light Mode default (#F5F5F2 warm alabaster canvas + #FFFFFF crisp surfaces + #1D5EFF electric cobalt accent matching the Glossy Ribbon emblem) with 1-click Warm Carbon Dark Mode (#141413) toggle.",
                    "Shot cards with live preview thumbnails, concise input -> output path routing, mono metadata chips, inline expand drawer, and off-canvas mobile/compact sidebar drawer below 860px.",
                    "Self-hosted variable Figtree UI typography paired with JetBrains Mono paths/logs, strict shape-locked corner scale (0/6/8/12/999 px), and Uizze anti-slop mechanical verification.",
                ],
            },
            {
                "title": "Cross-PC Desktop Reliability Fixes (v4.1.1 Included)",
                "tone": "warn",
                "items": [
                    "Fixed all Browse, Add .blend, Add Custom Blender, and Import Folder buttons on other Windows PCs via STA-dispatched WinForms dialogs, valid file filters, and a dedicated single-thread tkinter fallback.",
                    "Enabled file saves & exports in desktop WebView2 (Save Queue, Export .TXT, Settings Backup, Export .BAT/.SH, Download Prefilled .ipynb) with delayed Blob cleanup.",
                    "Fixed Color Tag palette popover click propagation, added .txt queue parsing, and isolated Microsoft Edge --app fallback (--user-data-dir) so the backend server stays running.",
                ],
            },
        ],
    },
    {
        "version": "4.1.1",
        "latest": False,
        "sections": [
            {
                "title": "Cross-PC Stability & Button Reliability Fixes",
                "tone": "",
                "items": [
                    "Fixed all Browse, Add .blend, Add Custom Blender, and Import Folder buttons in the Windows desktop app (STA-dispatched native WinForms dialogs + valid Windows file filter + dedicated tkinter fallback).",
                    "Enabled file saves & exports inside desktop WebView2 (Save Queue, Export .TXT, Settings Backup, Export .BAT/.SH, Download Prefilled .ipynb).",
                    "Fixed Color Tag palette popover closing immediately upon click and added .txt queue file import support.",
                    "Isolated Microsoft Edge fallback (--user-data-dir) so the local backend never shuts down prematurely if WebView2 falls back to Edge on another PC.",
                ],
            },
        ],
    },
    {
        "version": "4.1.0",
        "latest": False,
        "sections": [
            {
                "title": "Studio Matte Chassis Overhaul",
                "tone": "",
                "items": [
                    "Native frameless 32px desktop titlebar with Windows 11 rounded corners, native Aero Snap dragging, 8-edge resize, and taskbar-safe maximize/restore.",
                    "Inverted Depth matte slate chassis (#272C36 deck frame + #1B1E24 recessed queue well), self-hosted Barlow Condensed typography, and calibrated sky-blue (#61AFEF) + emerald (#4EC98B) accent discipline.",
                    "Full capsule job rows with micro-icon metric dividers, unified top studio deck, docked OUTPUT ticker, and circular startup splash screen.",
                    "New Glossy Ribbon emblem across desktop executable, Windows installer, splash screen, titlebar, and LAN web favicon.",
                ],
            },
            {
                "title": "Compact Window Fix",
                "tone": "warn",
                "items": [
                    "Keeps 2-column Blender/Colab & Scene Information cards side-by-side down to 680px window width so the workspace stays single-screen next to Blender.",
                ],
            },
        ],
    },
    {
        "version": "4.0.0",
        "latest": False,
        "sections": [
            {
                "title": "New Features (rak-render Studio)",
                "tone": "",
                "items": [
                    "Calm single-screen queue UI with Barlow & JetBrains Mono self-hosted typography, Light/Dark themes, and chunky R_ icon.",
                    "Automatic .blend scene inspection on drop (Scenes, View Layers, Cameras, Frame Start/End/Step, Resolution, Engine, Blender version) + live Reload in Job Data modal.",
                    "Unified Local PC <-> Google Colab GPU switch with zero-duplication output (frames/ & videos/ only).",
                    "Live LAN Web Dashboard toggle with pure-SVG QR Code, 4-digit PIN, and View-Only permission mode.",
                    "24/7 Telegram Bot with 1-time 6-digit PIN pairing (/pair), /start, /action, /screenshot, /pause, /resume, and /stop.",
                    "Render Scheduler (delay countdown or clock time), Custom Python Pre-Render Scripts, Multi-Blender version selector, and portable Settings Backup (.json).",
                ],
            },
            {
                "title": "Queue & Telemetry Improvements",
                "tone": "warn",
                "items": [
                    "Single-row draggable job pills with live search filter, color tags, expandable inline progress, and preview frame switcher.",
                    "Real-time CPU % telemetry alongside RAM, GPU %, VRAM, and temperature.",
                ],
            },
            {
                "title": "Render Reliability & Safety Guards",
                "tone": "err",
                "items": [
                    "Detects disabled Blender 5.2+ Main Output in audit and automatically re-enables use_file_output safely during render (zero silent empty sessions).",
                    "Strict integer tuple comparison prevents false 'newer Blender version' warnings.",
                    "Forces use_overwrite=True and use_placeholder=False inside Blender worker while using adaptive frame timeouts (avg x 3.0).",
                    "Telegram bot polling hot-reloads immediately when saving or importing settings (no restart required).",
                ],
            },
        ],
    },
    {
        "version": "3.1.1",
        "latest": False,
        "sections": [
            {
                "title": "Highlights",
                "tone": "",
                "items": [
                    "Single clean output folder (frames/ & videos/ only) with zero Drive Bridge duplication.",
                    "Per-frame Colab progress logging, Frame-1 GPU prep indicator, and 1-click Open Live Output buttons.",
                ],
            }
        ],
    },
]


def _ui_dir() -> str:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = os.path.join(meipass, "render_studio", "ui")
        if os.path.isdir(cand):
            return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")


def _read_ui_text(rel_path: str) -> str:
    full = os.path.join(_ui_dir(), rel_path)
    with open(full, "r", encoding="utf-8") as fh:
        return fh.read()


class StudioState:
    """Thread-safe shared desktop + LAN render orchestrator state."""

    def __init__(self, state_dir: Optional[str] = None, desktop_mode: bool = False) -> None:
        self.store = SessionStore(state_dir=state_dir)
        self.desktop_mode = bool(desktop_mode)
        self.lock = threading.RLock()
        self.running = False
        self.paused = False
        self.state = "IDLE"
        self.current_job = ""
        self.done_frames = 0
        self.total_frames = 0
        self.eta_min = 0.0
        self.last_error = ""
        self.preview_ts = 0.0
        self.preview_label = ""
        self.logs: Deque[str] = deque(maxlen=500)
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self.latest_preview_path = os.path.join(self.store.state_dir, "latest_preview.png")
        self.active_notifier: Optional[RemoteNotifier] = None
        self.pairing_pin: str = ""
        self.pending_external_jobs: List[Dict[str, Any]] = []
        self.update_state = "IDLE"
        self.update_pct = 0
        self.update_message = ""
        self.last_update_info: Dict[str, Any] = {}

        # Live LAN server & scheduler handles
        self.lan_server: Optional[ThreadingHTTPServer] = None
        self.lan_pin: str = ""
        self.lan_port: int = 8766
        self.lan_read_only: bool = False
        self.schedule_timer: Optional[threading.Timer] = None
        self.schedule_info: Dict[str, Any] = {"active": False, "mode": "", "fire_at_epoch": 0.0, "fire_at_label": ""}
        self._start_render_fn: Optional[Callable[[List[JobSpec], str], None]] = None
        self.on_reset_window: Optional[Callable[[], None]] = None

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            sched = dict(self.schedule_info)
            if sched.get("active") and sched.get("fire_at_epoch"):
                sched["remaining_sec"] = max(0, int(sched["fire_at_epoch"] - time.time()))
            else:
                sched["remaining_sec"] = 0
            return {
                "app_name": APP_NAME,
                "version": __version__,
                "desktop_mode": self.desktop_mode,
                "running": self.running,
                "paused": self.paused,
                "state": self.state,
                "current_job": self.current_job,
                "done_frames": self.done_frames,
                "total_frames": self.total_frames,
                "eta_min": round(self.eta_min, 1),
                "last_error": self.last_error,
                "preview_ts": self.preview_ts,
                "preview_label": self.preview_label,
                "has_preview": os.path.isfile(self.latest_preview_path),
                "logs": list(self.logs),
                "schedule": sched,
                "lan": self.lan_status_dict(),
            }

    def lan_status_dict(self, is_lan_client: bool = False) -> Dict[str, Any]:
        with self.lock:
            enabled = self.lan_server is not None
            ip = _get_lan_ip() if enabled else ""
            port = self.lan_server.server_address[1] if self.lan_server is not None else self.lan_port
            url = f"http://{ip}:{port}/?pin={self.lan_pin}" if (enabled and self.lan_pin) else ""
            local_url = f"http://127.0.0.1:{port}/?pin={self.lan_pin}" if (enabled and self.lan_pin) else ""
            return {
                "enabled": enabled,
                "port": port,
                "pin": self.lan_pin if enabled else "",
                "lan_ip": ip,
                "url": url,
                "local_url": local_url,
                "read_only": self.lan_read_only,
                "is_lan_client": is_lan_client,
            }

    def on_event(self, ev: Dict[str, Any]) -> None:
        msg = ev.get("message")
        kind = ev.get("type", "")
        with self.lock:
            if msg:
                self.logs.append(str(msg))
            if kind == "start":
                self.current_job = f"{ev.get('job_tag', '')} {ev.get('job_label', '')}".strip()
                self.done_frames = 0
                self.total_frames = 0
                self.eta_min = 0.0
            elif kind == "unit_start":
                self.done_frames = int(ev.get("existing", 0))
                self.total_frames = int(ev.get("total", 0))
            elif kind == "progress":
                self.done_frames = int(ev.get("done", self.done_frames))
                self.total_frames = int(ev.get("total", self.total_frames))
                self.eta_min = float(ev.get("eta_min", 0.0))
            elif kind == "pause":
                self.paused = True
            elif kind == "resume":
                self.paused = False
            if ev.get("preview_path"):
                self.preview_ts = time.time()
                self.preview_label = f"{self.current_job} (f{ev.get('frame', '')})" if ev.get("frame") else self.current_job

    def reload_telegram_bot(self, pairing_pin: str = "") -> Optional[RemoteNotifier]:
        """Restart 24/7 Telegram bot polling cleanly right after saving or importing settings."""
        with self.lock:
            old = self.active_notifier
            self.active_notifier = None
            if pairing_pin:
                self.pairing_pin = pairing_pin
        if old is not None:
            try:
                old.stop_bot_polling()
            except Exception:
                pass

        ncfg = NotifierConfig(**self.store.load_notifier_config())
        if not (ncfg.telegram_enabled() or (ncfg.telegram_token_set() and bool(self.pairing_pin))):
            return None

        def _on_start() -> str:
            with self.lock:
                if self.running:
                    return f"A render job is already running: {self.current_job or 'Queue'}."
            q = self.store.load_current_queue()
            items = q.get("jobs") or []
            if not items:
                return "Queue is empty. Add .blend jobs in rak-render first."
            try:
                jobs = [job_from_dict(it, index=i) for i, it in enumerate(items, start=1)]
                cfg = load_desktop_settings(state_dir=self.store.state_dir)
                if self._start_render_fn is not None:
                    self._start_render_fn(jobs, str(cfg.get("post_action") or "none"))
                    return f"Started queue '{q.get('queue_name', 'Queue')}' ({len(jobs)} job(s))."
            except Exception as exc:
                return f"Could not start queue: {exc}"
            return "Render launcher unavailable."

        def _on_action(act: str) -> str:
            save_desktop_settings({"post_action": act}, state_dir=self.store.state_dir)
            return f"After-rendering action updated to: {act}."

        def _on_paired(chat_id: str) -> None:
            cur = self.store.load_notifier_config()
            cur["telegram_chat_id"] = chat_id
            self.store.save_notifier_config(cur)
            with self.lock:
                self.pairing_pin = ""

        bot = RemoteNotifier(
            ncfg,
            status_provider=lambda: (
                f"rak-render Local PC | Job: {self.current_job or '-'} | State: {'PAUSED' if self.pause_event.is_set() else self.state}\n"
                f"Frames: {self.done_frames}/{self.total_frames} | ETA {self.eta_min:.1f}m"
            ),
            preview_provider=lambda: self.latest_preview_path,
            on_start=_on_start,
            on_pause=self.pause_event.set,
            on_resume=self.pause_event.clear,
            on_stop=self.cancel_event.set,
            on_action=_on_action,
            on_paired=_on_paired,
            pairing_pin=self.pairing_pin,
        )
        bot.start_bot_polling()
        with self.lock:
            self.active_notifier = bot
        return bot

    def cancel_schedule(self) -> None:
        with self.lock:
            if self.schedule_timer is not None:
                try:
                    self.schedule_timer.cancel()
                except Exception:
                    pass
                self.schedule_timer = None
            self.schedule_info = {"active": False, "mode": "", "fire_at_epoch": 0.0, "fire_at_label": ""}


def _picker_filetypes(title: str = "", file_kind: str = "") -> List[tuple[str, str]]:
    fk = (file_kind or "").strip().lower()
    tl = (title or "").lower()
    if fk == "exe" or "blender.exe" in tl:
        return [("Blender Executable", "*.exe"), ("All files", "*.*")]
    if fk == "py" or ".py" in tl:
        return [("Python Script", "*.py"), ("All files", "*.*")]
    return [("Blender Files", "*.blend"), ("Blender and Scripts", "*.blend;*.exe;*.py"), ("All files", "*.*")]


class _TkPickerWorker:
    """Single-thread persistent tkinter dialog worker for frozen builds."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._req_q: Optional["queue.Queue[Any]"] = None
        self._thread: Optional[threading.Thread] = None

    def _ensure_started(self) -> "queue.Queue[Any]":
        with self._lock:
            if self._req_q is None or self._thread is None or not self._thread.is_alive():
                req_q: "queue.Queue[Any]" = queue.Queue()
                self._req_q = req_q
                self._thread = threading.Thread(target=self._loop, args=(req_q,), daemon=True)
                self._thread.start()
            return self._req_q

    def _loop(self, req_q: "queue.Queue[Any]") -> None:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass

        while True:
            item = req_q.get()
            if item is None:
                break
            mode, title, file_kind, resp_q = item
            try:
                if mode == "file":
                    res = filedialog.askopenfilename(
                        parent=root,
                        title=title or "Select File",
                        filetypes=_picker_filetypes(title, file_kind),
                    )
                else:
                    res = filedialog.askdirectory(
                        parent=root,
                        title=title or "Select Folder",
                    )
                try:
                    root.update()
                except Exception:
                    pass
                resp_q.put((True, str(res or "")))
            except Exception as exc:
                resp_q.put((False, exc))

    def pick(self, mode: str, title: str = "", file_kind: str = "") -> str:
        req_q = self._ensure_started()
        resp_q: "queue.Queue[Any]" = queue.Queue(maxsize=1)
        req_q.put((mode, title, file_kind, resp_q))
        ok, payload = resp_q.get(timeout=180)
        if not ok:
            raise payload
        return str(payload or "")


_TK_PICKER = _TkPickerWorker()


def _pick_via_subprocess(mode: str, title: str = "", file_kind: str = "") -> str:
    ftypes = [[a, b] for a, b in _picker_filetypes(title, file_kind)]
    dlg_title = title or ("Select File" if mode == "file" else "Select Folder")
    code = (
        "import json, sys, tkinter as tk; from tkinter import filedialog; "
        "mode, dlg_title, ft_raw = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]); "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        "p = filedialog.askopenfilename(title=dlg_title, filetypes=[tuple(x) for x in ft_raw]) "
        "if mode == 'file' else filedialog.askdirectory(title=dlg_title); "
        "print(p or '')"
    )
    res = subprocess.run(
        [sys.executable, "-c", code, mode, dlg_title, json.dumps(ftypes)],
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "Dialog subprocess failed").strip())
    return (res.stdout or "").strip()


def _parse_jobs_from_payload(data: Dict[str, Any]) -> List[JobSpec]:
    if isinstance(data.get("jobs"), list) and len(data["jobs"]) > 0:
        return [job_from_dict(item, index=idx) for idx, item in enumerate(data["jobs"], start=1)]

    guard = GuardConfig(enabled=bool(data.get("guard_enabled", True)))
    preset = str(data.get("preset", "opsi_a_studio"))
    cam_mode = str(data.get("camera_mode", "auto"))
    f_range = str(data.get("frame_range", ""))
    allow_cpu = bool(data.get("allow_cpu", False))

    if data.get("queue_mode") and str(data.get("queue_text", "")).strip():
        return parse_queue_text(
            str(data["queue_text"]),
            preset=preset,
            camera_mode=cam_mode,
            frame_range=f_range,
            guard=guard,
            allow_cpu=allow_cpu,
        )

    in_spec = parse_target(str(data.get("input", "")), role="input")
    out_spec = parse_target(str(data.get("output", "")), role="output")
    f_start, f_end = parse_frame_range(f_range)
    raw_lbl = str(data.get("label", "")).strip()
    lbl = sanitize_label(raw_lbl) if raw_lbl else infer_label_from_input(in_spec)
    return [
        JobSpec(
            tag="P1",
            label=lbl,
            input_spec=in_spec,
            output_spec=out_spec,
            preset=preset,
            camera_mode=cam_mode,
            frame_start=f_start,
            frame_end=f_end,
            guard=guard,
            allow_cpu=allow_cpu,
        )
    ]


def _build_colab_payload_info(data: Dict[str, Any]) -> Dict[str, Any]:
    return build_colab_instructions(
        input_raw=str(data.get("input", "")),
        output_raw=str(data.get("output", "")),
        label=str(data.get("label", "")),
        queue_text=str(data.get("queue_text", "")) if data.get("queue_mode") else "",
        preset=str(data.get("preset", "opsi_a_studio")),
        camera_mode=str(data.get("camera_mode", "auto")),
        frame_range=str(data.get("frame_range", "")),
        max_crash_retries=int(data["max_crash_retries"]) if data.get("max_crash_retries") not in (None, "") else 2,
        on_job_error=str(data.get("on_job_error") or "skip"),
        resolution_scale=int(data["resolution_scale"]) if data.get("resolution_scale") else None,
        custom_samples=int(data["custom_samples"]) if data.get("custom_samples") else None,
        scene_name=str(data.get("scene_name") or ""),
        safety_guard=bool(data.get("safety_guard", True)),
    )


def _validate_job_item(item: Dict[str, Any]) -> Dict[str, Any]:
    in_raw = str(item.get("input") or "").strip()
    out_raw = str(item.get("output") or "").strip()
    if not in_raw or not out_raw:
        return {"ok": False, "message": "Missing path"}
    try:
        in_spec = parse_target(in_raw, role="input")
        out_spec = parse_target(out_raw, role="output")
    except Exception as e:
        return {"ok": False, "message": str(e)}
    if in_spec.kind == "local" and not os.path.isfile(in_spec.value):
        return {"ok": False, "message": ".blend file not found"}
    if in_spec.is_drive() or out_spec.is_drive():
        return {"ok": True, "message": "Drive OK"}
    return {"ok": True, "message": "Ready"}


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _resolve_bridge_state(state_dir: str) -> tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    cfg = load_desktop_settings(state_dir=state_dir)
    roots = detect_drive_roots()
    bridge_dir = ""
    saved_root = (cfg.get("bridge_root") or "").strip()
    if saved_root and os.path.isdir(saved_root):
        bridge_dir = saved_root
    if not bridge_dir:
        for r in roots:
            if r.get("bridge_exists") and os.path.isdir(str(r.get("bridge_path") or "")):
                bridge_dir = str(r["bridge_path"])
                break
    return cfg, roots, bridge_dir


def _bridge_status_payload(state: StudioState) -> Dict[str, Any]:
    cfg, roots, bridge_dir = _resolve_bridge_state(state.store.state_dir)
    active = bool(bridge_dir and os.path.isdir(bridge_dir))
    if active:
        progress = scan_bridge_output_progress(
            bridge_dir,
            auto_mirror=bool(cfg.get("auto_mirror_to_local", True)),
            mirror_frames=bool(cfg.get("mirror_frames", False)),
        )
        prev_p = str(progress.get("latest_preview_path") or "")
        if prev_p and os.path.isfile(prev_p):
            try:
                pmt = os.path.getmtime(prev_p)
                with state.lock:
                    if (not state.running) and pmt > state.preview_ts:
                        tmp_prev = f"{state.latest_preview_path}.{os.getpid()}.tmp"
                        shutil.copy2(prev_p, tmp_prev)
                        os.replace(tmp_prev, state.latest_preview_path)
                        state.preview_ts = pmt
                        state.preview_label = "Colab Bridge (Latest)"
            except OSError:
                pass
    else:
        progress = {
            "has_active_queue": False,
            "created_at": "",
            "jobs": [],
            "total_frames_synced": 0,
            "total_frames_expected": 0,
            "latest_preview_path": "",
            "all_videos_ready": False,
        }
    return {
        "ok": True,
        "bridge_active": active,
        "bridge_dir": bridge_dir,
        "settings": cfg,
        "detected_roots": roots,
        "progress": progress,
    }


def _collect_preview_frames(state: StudioState, limit: int = 80) -> List[Dict[str, str]]:
    """Collect recent rendered PNG frames across active queue & Bridge output folders."""
    roots: List[tuple[str, str]] = []
    q = state.store.load_current_queue()
    for item in q.get("jobs") or []:
        out_raw = str(item.get("output") or "").strip()
        lbl = str(item.get("label") or "Job")
        if out_raw:
            try:
                spec = parse_target(out_raw, role="output")
                if spec.kind == "local" and os.path.isdir(spec.value):
                    roots.append((lbl, spec.value))
            except Exception:
                pass
    _, _, bridge_dir = _resolve_bridge_state(state.store.state_dir)
    if bridge_dir and os.path.isdir(bridge_dir):
        prog = scan_bridge_output_progress(bridge_dir, auto_mirror=False)
        for bj in prog.get("jobs") or []:
            outd = str(bj.get("output_dir") or "")
            if outd and os.path.isdir(outd):
                roots.append((str(bj.get("label") or "Colab"), outd))

    collected: List[tuple[float, Dict[str, str]]] = []
    seen = set()
    for job_lbl, rpath in roots:
        for sub in ("frames", "01_FRAMES"):
            fdir = os.path.join(rpath, sub)
            if not os.path.isdir(fdir):
                continue
            for dirpath, _, fns in os.walk(fdir):
                unit = os.path.basename(dirpath)
                for fn in fns:
                    if not fn.lower().endswith(".png") or fn.startswith(".tmp_"):
                        continue
                    fp = os.path.abspath(os.path.join(dirpath, fn))
                    if fp.lower() in seen:
                        continue
                    seen.add(fp.lower())
                    try:
                        st = os.stat(fp)
                        if st.st_size > 1024:
                            collected.append((st.st_mtime, {"job": job_lbl, "unit": unit, "name": fn, "path": fp}))
                    except OSError:
                        pass
    collected.sort(key=lambda t: t[0], reverse=True)
    return [item for _, item in collected[:limit]]


def _is_safe_preview_file(state: StudioState, candidate_path: str) -> bool:
    cand = os.path.abspath(candidate_path)
    if not os.path.isfile(cand) or not cand.lower().endswith(".png"):
        return False
    if os.path.normcase(cand) == os.path.normcase(os.path.abspath(state.latest_preview_path)):
        return True
    allowed = {os.path.normcase(os.path.abspath(f["path"])) for f in _collect_preview_frames(state, limit=250)}
    return os.path.normcase(cand) in allowed


def create_server(
    port: int = 8765,
    lan_mode: bool = False,
    state_dir: Optional[str] = None,
    pin: Optional[str] = None,
    native_picker: Optional[Callable[[str], str]] = None,
    desktop_mode: bool = False,
    on_update_exit: Optional[Callable[[], None]] = None,
    on_reset_window: Optional[Callable[[], None]] = None,
    shared_state: Optional[StudioState] = None,
) -> ThreadingHTTPServer:
    state = shared_state or StudioState(state_dir=state_dir, desktop_mode=desktop_mode)
    if on_reset_window is not None:
        state.on_reset_window = on_reset_window
    lan_pin = pin or (state.lan_pin if (lan_mode and state.lan_pin) else (f"{secrets.randbelow(10000):04d}" if lan_mode else ""))

    def _invoke_native_picker(mode: str, title: str, file_kind: str) -> Optional[str]:
        if native_picker is None:
            return None
        try:
            params = list(inspect.signature(native_picker).parameters.values())
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
            pos_count = sum(
                1
                for p in params
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            )
            if has_varargs or pos_count >= 3:
                return native_picker(mode, title, file_kind)  # type: ignore[call-arg]
            if pos_count == 2:
                return native_picker(mode, title)  # type: ignore[call-arg]
            return native_picker(mode)
        except TypeError:
            return native_picker(mode)

    def _pick_path(mode: str, title: str = "", file_kind: str = "") -> str:
        if native_picker is not None:
            try:
                res = _invoke_native_picker(mode, title, file_kind)
                if res is not None:
                    return str(res)
            except Exception:
                pass
        if getattr(sys, "frozen", False):
            return _TK_PICKER.pick(mode, title=title, file_kind=file_kind)
        return _pick_via_subprocess(mode, title=title, file_kind=file_kind)

    def _begin_local_render(jobs: List[JobSpec], post_action: str = "none") -> None:
        with state.lock:
            if state.running:
                raise RuntimeError("A render job is already running.")
            state.running = True
            state.paused = False
            state.state = "RUNNING"
            state.last_error = ""
            state.logs.clear()
            state.cancel_event.clear()
            state.pause_event.clear()
        state.cancel_schedule()

        state.store.save_session(jobs, status="RUNNING", current_index=0)
        cfg = load_desktop_settings(state_dir=state.store.state_dir)
        default_bin = (cfg.get("default_blender_bin") or "").strip() or None
        state.reload_telegram_bot()
        notifier = state.active_notifier

        def _worker() -> None:
            was_cancelled = False
            try:
                results = run_queue(
                    jobs,
                    backend="local",
                    blender_bin=default_bin,
                    cancel_event=state.cancel_event,
                    pause_event=state.pause_event,
                    event_cb=state.on_event,
                    notifier=notifier,
                    preview_out_path=state.latest_preview_path,
                )
                for r in results:
                    units = r.get("units") or {}
                    f_ok = sum(u.get("frames_ok", 0) for u in units.values()) if units else 0
                    f_exp = sum(u.get("frames_expected", 0) for u in units.values()) if units else 0
                    state.store.append_history(
                        {
                            "tag": r.get("project", "P1"),
                            "label": r.get("label", "-"),
                            "backend": r.get("backend", "local"),
                            "status": "DONE" if r.get("all_complete") else r.get("status", "INCOMPLETE"),
                            "frames_ok": f_ok,
                            "frames_expected": f_exp,
                            "elapsed_sec": r.get("elapsed_sec", 0),
                            "output": r.get("output", ""),
                        }
                    )
                state.store.clear_session()
                with state.lock:
                    state.state = "DONE"
            except CancelledByUser:
                was_cancelled = True
                state.store.save_session(jobs, status="STOPPED", current_index=0)
                with state.lock:
                    state.state = "STOPPED"
                    state.logs.append("Render cancelled by user.")
            except Exception as err:
                was_cancelled = True
                state.store.save_session(jobs, status="ERROR", current_index=0)
                with state.lock:
                    state.state = "ERROR"
                    state.last_error = str(err)
                    state.logs.append(f"ERROR: {err}")
            finally:
                with state.lock:
                    state.running = False
                    state.paused = False
                    state.pause_event.clear()
                if (not was_cancelled) and post_action != "none":
                    try:
                        execute_post_render_action(post_action)
                    except Exception as pe:
                        with state.lock:
                            state.logs.append(f"WARN_POST_ACTION: {pe}")

        threading.Thread(target=_worker, daemon=True).start()

    if state._start_render_fn is None:
        state._start_render_fn = _begin_local_render
    if shared_state is None:
        state.reload_telegram_bot()

    def _start_lan_live(req_port: Optional[int] = None, read_only: Optional[bool] = None) -> Dict[str, Any]:
        with state.lock:
            if read_only is not None:
                state.lan_read_only = bool(read_only)
            if state.lan_server is not None:
                save_desktop_settings(
                    {"lan_enabled": True, "lan_read_only": state.lan_read_only, "lan_port": state.lan_port},
                    state_dir=state.store.state_dir,
                )
                return state.lan_status_dict()

            target_port = int(req_port or state.lan_port or 8766)
            pin_code = f"{secrets.randbelow(10000):04d}"
            state.lan_pin = pin_code
            lan_srv = create_server(
                port=target_port,
                lan_mode=True,
                state_dir=state.store.state_dir,
                pin=pin_code,
                native_picker=native_picker,
                desktop_mode=state.desktop_mode,
                on_update_exit=on_update_exit,
                on_reset_window=state.on_reset_window,
                shared_state=state,
            )
            state.lan_server = lan_srv
            state.lan_port = lan_srv.server_address[1]
            threading.Thread(target=lan_srv.serve_forever, daemon=True).start()
            save_desktop_settings(
                {"lan_enabled": True, "lan_read_only": state.lan_read_only, "lan_port": state.lan_port},
                state_dir=state.store.state_dir,
            )
            return state.lan_status_dict()

    def _stop_lan_live() -> Dict[str, Any]:
        srv_to_close: Optional[ThreadingHTTPServer] = None
        with state.lock:
            srv_to_close = state.lan_server
            state.lan_server = None
            state.lan_pin = ""
            save_desktop_settings({"lan_enabled": False}, state_dir=state.store.state_dir)
        if srv_to_close is not None:
            threading.Thread(target=lambda: (srv_to_close.shutdown(), srv_to_close.server_close()), daemon=True).start()
        return state.lan_status_dict()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _check_pin(self, query: Dict[str, List[str]]) -> bool:
            if not lan_mode:
                return True
            hdr = (self.headers.get("X-BRS-Pin") or self.headers.get("X-RAK-Pin") or "").strip()
            qpin = (query.get("pin", [""])[0] or "").strip()
            cookie_hdr = self.headers.get("Cookie") or ""
            cpin = ""
            if cookie_hdr:
                c = SimpleCookie()
                c.load(cookie_hdr)
                if "brs_pin" in c:
                    cpin = c["brs_pin"].value.strip()
            return bool(lan_pin) and (hdr == lan_pin or qpin == lan_pin or cpin == lan_pin)

        def _send_json(self, obj: Any, code: int = HTTPStatus.OK) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, raw: bytes, ctype: str, code: int = HTTPStatus.OK, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            ln = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(ln) if ln > 0 else b"{}"
            return json.loads(body.decode("utf-8"))

        def _check_lan_write_allowed(self) -> bool:
            if lan_mode and state.lan_read_only:
                self._send_json({"error": "LAN dashboard is in View-Only mode."}, HTTPStatus.FORBIDDEN)
                return False
            return True

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if path == "/":
                if lan_mode and not self._check_pin(query):
                    has_bad = "pin" in query
                    err_html = '<div class="err">Invalid PIN, please try again.</div>' if has_bad else ""
                    raw = _PIN_LOGIN_HTML.replace("__ERR__", err_html).encode("utf-8")
                    self._send_bytes(raw, "text/html; charset=utf-8")
                    return

                lan_pill = f'<span class="pill-badge ok mono">LAN PIN: {lan_pin}</span>' if lan_mode else ""
                html_doc = (
                    _read_ui_text("index.html")
                    .replace("__APP_TITLE__", APP_NAME)
                    .replace("__VER__", __version__)
                    .replace("__LAN_PILL__", lan_pill)
                    .replace("__COLAB_URL__", COLAB_NOTEBOOK_URL)
                    .replace("__ICONS_SPRITE__", _read_ui_text("icons.svg"))
                )
                extra_h: Dict[str, str] = {"Cache-Control": "no-store"}
                if lan_mode and query.get("pin", [""])[0] == lan_pin:
                    extra_h["Set-Cookie"] = f"brs_pin={lan_pin}; HttpOnly; SameSite=Lax; Path=/"
                self._send_bytes(html_doc.encode("utf-8"), "text/html; charset=utf-8", extra_headers=extra_h)
                return

            if path in ("/ui/icon-64.png", "/ui/icon-256.png"):
                icon_file = os.path.join(_ui_dir(), os.path.basename(path))
                if os.path.isfile(icon_file):
                    with open(icon_file, "rb") as fh:
                        self._send_bytes(fh.read(), "image/png", extra_headers={"Cache-Control": "public, max-age=3600"})
                    return

            if not self._check_pin(query):
                self._send_json({"error": "Invalid or missing LAN PIN."}, HTTPStatus.UNAUTHORIZED)
                return

            if path.startswith("/ui/"):
                rel = path[len("/ui/") :].lstrip("/")
                ui_root = os.path.abspath(_ui_dir())
                cand = os.path.abspath(os.path.join(ui_root, *rel.split("/")))
                if not cand.startswith(ui_root) or not os.path.isfile(cand):
                    self._send_json({"error": "UI asset not found"}, HTTPStatus.NOT_FOUND)
                    return
                ext = os.path.splitext(cand)[1].lower()
                ctype = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".svg": "image/svg+xml; charset=utf-8",
                    ".woff2": "font/woff2",
                    ".png": "image/png",
                    ".html": "text/html; charset=utf-8",
                }.get(ext, mimetypes.guess_type(cand)[0] or "application/octet-stream")
                with open(cand, "rb") as fh:
                    cache_hdr = "public, max-age=3600" if ext in (".woff2", ".png") else "no-store"
                    self._send_bytes(fh.read(), ctype, extra_headers={"Cache-Control": cache_hdr})
                return

            if path == "/api/doctor":
                self._send_json(run_doctor())
            elif path == "/api/hardware":
                self._send_json(get_live_hardware_stats())
            elif path == "/api/status":
                snap = state.snapshot()
                snap["lan"] = state.lan_status_dict(is_lan_client=lan_mode)
                self._send_json(snap)
            elif path == "/api/session":
                self._send_json({"session": state.store.load_session()})
            elif path == "/api/history":
                self._send_json({"history": state.store.load_history()})
            elif path == "/api/notifier":
                self._send_json(state.store.load_notifier_config())
            elif path == "/api/settings":
                self._send_json(load_desktop_settings(state_dir=state.store.state_dir))
            elif path == "/api/settings/export":
                cfg = load_desktop_settings(state_dir=state.store.state_dir)
                bundle = state.store.export_settings_backup(cfg)
                raw = json.dumps(bundle, indent=2, ensure_ascii=False).encode("utf-8")
                self._send_bytes(
                    raw,
                    "application/json; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="rak_render_backup.json"'},
                )
            elif path == "/api/queue/state":
                self._send_json(state.store.load_current_queue())
            elif path == "/api/blenders":
                cfg = load_desktop_settings(state_dir=state.store.state_dir)
                self._send_json(
                    {
                        "blenders": list_managed_blenders(cfg.get("custom_blenders")),
                        "default_blender_bin": cfg.get("default_blender_bin", ""),
                    }
                )
            elif path == "/api/lan/status":
                self._send_json(state.lan_status_dict(is_lan_client=lan_mode))
            elif path == "/api/lan/qr.svg":
                st_lan = state.lan_status_dict(is_lan_client=lan_mode)
                target_url = st_lan.get("url") or st_lan.get("local_url") or f"http://{_get_lan_ip()}:{port}/"
                svg = generate_qr_svg(target_url, module_size=6, border=2)
                self._send_bytes(svg.encode("utf-8"), "image/svg+xml; charset=utf-8", extra_headers={"Cache-Control": "no-store"})
            elif path == "/api/bridge/status":
                self._send_json(_bridge_status_payload(state))
            elif path == "/api/release-notes":
                self._send_json({"ok": True, "releases": _RELEASE_NOTES_DATA})
            elif path == "/api/update/check":
                info = check_for_updates()
                with state.lock:
                    state.last_update_info = info
                self._send_json(info)
            elif path == "/api/update/status":
                with state.lock:
                    self._send_json(
                        {
                            "state": state.update_state,
                            "pct": state.update_pct,
                            "message": state.update_message,
                            "info": state.last_update_info,
                            "releases_url": RELEASES_PAGE_URL,
                        }
                    )
            elif path == "/api/logs.txt":
                with state.lock:
                    txt = "\n".join(state.logs) + "\n"
                self._send_bytes(
                    txt.encode("utf-8"),
                    "text/plain; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="rak_render_log.txt"'},
                )
            elif path == "/api/preview/frames":
                self._send_json({"ok": True, "frames": _collect_preview_frames(state)})
            elif path == "/api/preview/file":
                fp = (query.get("path", [""])[0] or "").strip()
                if not fp or not _is_safe_preview_file(state, fp):
                    self._send_json({"error": "Preview file not found or disallowed"}, HTTPStatus.NOT_FOUND)
                    return
                with open(fp, "rb") as fh:
                    self._send_bytes(fh.read(), "image/png", extra_headers={"Cache-Control": "no-store"})
            elif path == "/api/preview-latest":
                if not os.path.isfile(state.latest_preview_path):
                    self._send_json({"error": "No preview available yet"}, HTTPStatus.NOT_FOUND)
                    return
                with open(state.latest_preview_path, "rb") as fh:
                    self._send_bytes(fh.read(), "image/png", extra_headers={"Cache-Control": "no-store"})
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if path in ("/ui/icon-64.png", "/ui/icon-256.png"):
                icon_file = os.path.join(_ui_dir(), os.path.basename(path))
                if os.path.isfile(icon_file):
                    with open(icon_file, "rb") as fh:
                        self._send_bytes(fh.read(), "image/png", extra_headers={"Cache-Control": "public, max-age=3600"})
                    return

            if not self._check_pin(query):
                self._send_json({"error": "Invalid or missing LAN PIN."}, HTTPStatus.UNAUTHORIZED)
                return
            if not self._check_lan_write_allowed():
                return
            if path == "/api/schedule":
                state.cancel_schedule()
                self._send_json({"ok": True, "schedule": state.snapshot()["schedule"]})
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if path in ("/ui/icon-64.png", "/ui/icon-256.png"):
                icon_file = os.path.join(_ui_dir(), os.path.basename(path))
                if os.path.isfile(icon_file):
                    with open(icon_file, "rb") as fh:
                        self._send_bytes(fh.read(), "image/png", extra_headers={"Cache-Control": "public, max-age=3600"})
                    return

            if not self._check_pin(query):
                self._send_json({"error": "Invalid or missing LAN PIN."}, HTTPStatus.UNAUTHORIZED)
                return

            if not self._check_lan_write_allowed():
                return

            if path in ("/api/pick-file", "/api/pick-folder"):
                try:
                    data = self._read_json()
                except Exception:
                    data = {}
                try:
                    req_title = str((data or {}).get("title") or "").strip()
                    req_kind = str((data or {}).get("kind") or "").strip()
                    mode = "file" if path == "/api/pick-file" else "folder"
                    self._send_json({"path": _pick_path(mode, title=req_title, file_kind=req_kind)})
                except Exception as e:
                    self._send_json({"error": f"Could not open system dialog: {e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            elif path == "/api/open-folder":
                if lan_mode:
                    self._send_json(
                        {"error": "Opening PC File Explorer is disabled in LAN mode for security."},
                        HTTPStatus.FORBIDDEN,
                    )
                    return
                try:
                    data = self._read_json()
                    raw_path = str(data.get("path") or "").strip()
                    if not raw_path:
                        self._send_json({"error": "Local folder does not exist yet or is not a PC folder."}, HTTPStatus.BAD_REQUEST)
                        return
                    spec = parse_target(raw_path, role="output")
                    if spec.kind != "local" or not os.path.isdir(spec.value):
                        self._send_json({"error": "Local folder does not exist yet or is not a PC folder."}, HTTPStatus.BAD_REQUEST)
                        return
                    abs_path = os.path.abspath(spec.value)
                    if sys.platform.startswith("win"):
                        os.startfile(abs_path)  # type: ignore[attr-defined]
                    elif sys.platform == "darwin":
                        subprocess.Popen(["open", abs_path])
                    else:
                        subprocess.Popen(["xdg-open", abs_path])
                    self._send_json({"ok": True, "path": abs_path})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/scan-folder":
                try:
                    data = self._read_json()
                    folder = str(data.get("folder") or "").strip() or _pick_path(
                        "folder",
                        title="Select Folder Containing .blend Files",
                    )
                    if not folder:
                        self._send_json({"folder": "", "files": []})
                        return
                    files = scan_blend_folder(folder, recursive=bool(data.get("recursive", False)))
                    self._send_json({"folder": folder, "files": files})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/inspect-blend":
                try:
                    data = self._read_json()
                    bp = str(data.get("path") or "").strip()
                    cfg = load_desktop_settings(state_dir=state.store.state_dir)
                    bbin = str(data.get("blender_bin") or cfg.get("default_blender_bin") or "").strip() or None
                    sc_name = str(data.get("scene_name") or "").strip()
                    force = bool(data.get("force_reload", False))
                    info = inspect_blend_file(bp, blender_bin=bbin, scene_name=sc_name, force_reload=force)
                    self._send_json(info)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/blenders/add":
                try:
                    data = self._read_json()
                    exe_p = str(data.get("path") or "").strip()
                    probed = probe_blender_executable(exe_p)
                    if not probed:
                        raise ValueError("Selected file is not a valid Blender executable.")
                    cfg = load_desktop_settings(state_dir=state.store.state_dir)
                    customs = list(cfg.get("custom_blenders") or [])
                    if all(os.path.normcase(x) != os.path.normcase(probed["path"]) for x in customs):
                        customs.append(probed["path"])
                    save_desktop_settings({"custom_blenders": customs}, state_dir=state.store.state_dir)
                    self._send_json({"ok": True, "added": probed, "blenders": list_managed_blenders(customs)})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/blenders/remove":
                try:
                    data = self._read_json()
                    target_p = str(data.get("path") or "").strip()
                    cfg = load_desktop_settings(state_dir=state.store.state_dir)
                    customs = [x for x in (cfg.get("custom_blenders") or []) if os.path.normcase(x) != os.path.normcase(target_p)]
                    upd: Dict[str, Any] = {"custom_blenders": customs}
                    if os.path.normcase(str(cfg.get("default_blender_bin") or "")) == os.path.normcase(target_p):
                        upd["default_blender_bin"] = ""
                    save_desktop_settings(upd, state_dir=state.store.state_dir)
                    self._send_json({"ok": True, "blenders": list_managed_blenders(customs)})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/settings":
                try:
                    data = self._read_json()
                    saved = save_desktop_settings(data, state_dir=state.store.state_dir)
                    self._send_json(saved)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/settings/import":
                try:
                    bundle = self._read_json()
                    res = state.store.import_settings_backup(
                        bundle,
                        save_desktop_fn=lambda d: save_desktop_settings(d, state_dir=state.store.state_dir),
                    )
                    state.reload_telegram_bot()
                    self._send_json(res)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/window/reset":
                if state.on_reset_window is not None:
                    state.on_reset_window()
                save_desktop_settings(
                    {"window_geometry": {"width": 1120, "height": 660, "x": None, "y": None}},
                    state_dir=state.store.state_dir,
                )
                self._send_json({"ok": True})
            elif path == "/api/queue/parse-text":
                try:
                    data = self._read_json()
                    raw_text = str(data.get("text") or "")
                    parsed = parse_queue_text(raw_text)
                    if not parsed:
                        raise ValueError("No valid queue jobs found in text file.")
                    out_jobs: List[Dict[str, Any]] = []
                    for j in parsed:
                        d = job_to_dict(j)
                        d["input"] = (
                            j.input_spec.value if j.input_spec.kind == "local" else str(d.get("input") or "").strip()
                        )
                        d["output"] = (
                            j.output_spec.value if j.output_spec.kind == "local" else str(d.get("output") or "").strip()
                        )
                        out_jobs.append(d)
                    self._send_json({"ok": True, "jobs": out_jobs})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/queue/state":
                try:
                    data = self._read_json()
                    saved = state.store.save_current_queue(
                        list(data.get("jobs") or []),
                        str(data.get("queue_name") or "New Queue"),
                    )
                    save_desktop_settings({"last_queue_name": saved["queue_name"]}, state_dir=state.store.state_dir)
                    self._send_json({"ok": True, **saved})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/lan/toggle":
                if lan_mode:
                    self._send_json({"error": "LAN server can only be toggled from the desktop host."}, HTTPStatus.FORBIDDEN)
                    return
                try:
                    data = self._read_json()
                    enabled = bool(data.get("enabled", True))
                    ro = data.get("read_only")
                    if enabled:
                        res = _start_lan_live(req_port=data.get("port"), read_only=ro)
                    else:
                        if ro is not None:
                            with state.lock:
                                state.lan_read_only = bool(ro)
                            save_desktop_settings({"lan_read_only": state.lan_read_only}, state_dir=state.store.state_dir)
                        res = _stop_lan_live()
                    self._send_json(res)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/telegram/pair":
                try:
                    data = self._read_json()
                    tok = str(data.get("telegram_token") or "").strip() or state.store.load_notifier_config().get("telegram_token", "")
                    if not tok:
                        raise ValueError("Enter your Telegram Bot Token first.")
                    cur = state.store.load_notifier_config()
                    cur["telegram_token"] = tok
                    cur["telegram_chat_id"] = ""
                    state.store.save_notifier_config(cur)

                    tmp_bot = RemoteNotifier(NotifierConfig(telegram_token=tok))
                    check = tmp_bot.validate_bot_token()
                    bot_user = str(check.get("username") or "")
                    pin_6 = f"{secrets.randbelow(1000000):06d}"
                    state.reload_telegram_bot(pairing_pin=pin_6)
                    self._send_json({"ok": True, "pin": pin_6, "bot_username": bot_user, "token_valid": bool(check.get("ok"))})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/schedule":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    post_action = str(data.get("post_action") or "none")
                    mode = str(data.get("mode") or "delay").lower()
                    delay_sec = 0.0
                    if mode == "time":
                        hm = str(data.get("target_time") or "").strip()
                        parts = hm.split(":")
                        if len(parts) != 2:
                            raise ValueError("Invalid target_time (expected HH:MM).")
                        hh, mm = int(parts[0]), int(parts[1])
                        now_lt = time.localtime()
                        now_ep = time.time()
                        cand = time.mktime((now_lt.tm_year, now_lt.tm_mon, now_lt.tm_mday, hh, mm, 0, 0, 0, -1))
                        if cand <= now_ep + 2:
                            cand += 86400
                        delay_sec = cand - now_ep
                    else:
                        mins = max(0.05, float(data.get("minutes") or 30))
                        delay_sec = mins * 60.0

                    fire_epoch = time.time() + delay_sec
                    fire_label = time.strftime("%H:%M", time.localtime(fire_epoch))
                    state.cancel_schedule()

                    def _fire() -> None:
                        try:
                            _begin_local_render(jobs, post_action=post_action)
                        except Exception as exc:
                            with state.lock:
                                state.logs.append(f"SCHEDULE_ERROR: {exc}")

                    t = threading.Timer(delay_sec, _fire)
                    t.daemon = True
                    with state.lock:
                        state.schedule_timer = t
                        state.schedule_info = {
                            "active": True,
                            "mode": mode,
                            "fire_at_epoch": fire_epoch,
                            "fire_at_label": fire_label,
                        }
                    t.start()
                    self._send_json({"ok": True, "schedule": state.snapshot()["schedule"]})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/bridge/config":
                try:
                    data = self._read_json()
                    save_data = dict(data)
                    raw_root = str(data.get("bridge_root") or "").strip()
                    if raw_root:
                        save_data["bridge_root"] = ensure_bridge_folder(raw_root)
                    save_desktop_settings(save_data, state_dir=state.store.state_dir)
                    self._send_json(_bridge_status_payload(state))
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/bridge/stage-and-open":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    raw_root = str(data.get("bridge_root") or "").strip()
                    if raw_root:
                        bridge_dir = ensure_bridge_folder(raw_root)
                        save_desktop_settings({"bridge_root": bridge_dir}, state_dir=state.store.state_dir)
                    else:
                        _, _, bridge_dir = _resolve_bridge_state(state.store.state_dir)
                    if not bridge_dir:
                        raise ValueError("Select & enable a Google Drive Bridge folder first.")
                    res = stage_jobs_for_colab_bridge(jobs, bridge_dir)
                    if data.get("open_browser", True):
                        webbrowser.open(COLAB_NOTEBOOK_URL)
                    self._send_json(res)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/install-addon":
                try:
                    self._send_json(install_blender_addon_to_local_blenders())
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/update/apply":
                if lan_mode:
                    self._send_json({"error": "Updates can only be triggered from the main PC."}, HTTPStatus.FORBIDDEN)
                    return
                with state.lock:
                    if state.update_state in ("DOWNLOADING", "INSTALLING"):
                        self._send_json({"error": "An update is already in progress."}, HTTPStatus.CONFLICT)
                        return
                try:
                    data = self._read_json()
                    info = check_for_updates()
                    dl_url = str(data.get("download_url") or info.get("download_url") or "").strip()
                    asset_name = str(data.get("asset_name") or info.get("asset_name") or "").strip()
                    if not dl_url or (not data.get("download_url") and not info.get("update_available")):
                        raise ValueError(info.get("error") or "No update installer is ready to download.")
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    return

                with state.lock:
                    state.update_state = "DOWNLOADING"
                    state.update_pct = 0
                    state.update_message = "Downloading new installer..."

                def _run_update() -> None:
                    try:
                        def _on_prog(done: int, total: int) -> None:
                            pct = int(done * 100 / total) if total > 0 else 0
                            with state.lock:
                                state.update_pct = min(99, pct)
                                mb_d = done / 1048576
                                mb_t = total / 1048576 if total > 0 else 0
                                state.update_message = (
                                    f"Downloading {pct}% ({mb_d:.1f}/{mb_t:.1f} MB)..."
                                    if total > 0
                                    else f"Downloading {mb_d:.1f} MB..."
                                )

                        exe_path = download_installer(dl_url, filename=asset_name or None, progress_cb=_on_prog)
                        with state.lock:
                            state.update_state = "INSTALLING"
                            state.update_pct = 100
                            state.update_message = "Installing update & relaunching app..."
                        launch_installer_update(exe_path, on_exit_cb=on_update_exit)
                    except Exception as err:
                        with state.lock:
                            state.update_state = "ERROR"
                            state.update_message = f"Update failed: {err}"

                threading.Thread(target=_run_update, daemon=True).start()
                self._send_json({"ok": True, "state": "DOWNLOADING"})
            elif path == "/api/validate-jobs":
                try:
                    data = self._read_json()
                    res = [_validate_job_item(x) for x in (data.get("jobs") or [])]
                    self._send_json({"results": res})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/queue/append":
                try:
                    data = self._read_json()
                    item = {
                        "label": str(data.get("label") or ""),
                        "input": str(data.get("input") or ""),
                        "output": str(data.get("output") or ""),
                        "preset": str(data.get("preset") or "opsi_a_studio"),
                        "camera_mode": str(data.get("camera_mode") or "auto"),
                        "camera_name": str(data.get("camera_name") or ""),
                        "frames": str(data.get("frames") or ""),
                        "frame_step": data.get("frame_step") or 1,
                        "resolution_x": data.get("resolution_x"),
                        "resolution_y": data.get("resolution_y"),
                        "resolution_scale": data.get("resolution_scale") or 100,
                        "scene_name": str(data.get("scene_name") or ""),
                        "view_layer": str(data.get("view_layer") or ""),
                        "render_engine": str(data.get("render_engine") or ""),
                    }
                    with state.lock:
                        state.pending_external_jobs.append(item)
                        cnt = len(state.pending_external_jobs)
                    self._send_json({"ok": True, "queued": cnt})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/queue/consume-external":
                with state.lock:
                    items = list(state.pending_external_jobs)
                    state.pending_external_jobs.clear()
                self._send_json({"items": items})
            elif path == "/api/session/clear":
                state.store.clear_session()
                self._send_json({"ok": True})
            elif path == "/api/notifier":
                try:
                    saved = state.store.save_notifier_config(self._read_json())
                    state.reload_telegram_bot()
                    self._send_json(saved)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/test-notify":
                cfg_d = state.store.load_notifier_config()
                cfg = NotifierConfig(**cfg_d)
                if not cfg.is_enabled():
                    self._send_json(
                        {"error": "Enter a Telegram Bot Token + Chat ID (or pair via PIN) or Discord Webhook first."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                RemoteNotifier(cfg).send_message(f"Test notification from rak-render v{__version__} succeeded!")
                self._send_json({"ok": True, "message": "Test message sent!"})
            elif path == "/api/colab-config":
                try:
                    info = _build_colab_payload_info(self._read_json())
                    self._send_json(info)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/colab-notebook":
                try:
                    info = _build_colab_payload_info(self._read_json())
                    if not info.get("MULTI_JOB_QUEUE") and (not info.get("INPUT_BLEND") or not info.get("OUTPUT_FOLDER")):
                        raise ValueError("Enter a .blend file and output folder first.")
                    prefill_nb = dict(info)
                    prefill_nb["QUICK_CONFIG"] = ""
                    nb = build_notebook(prefill=prefill_nb)
                    raw_lbl = info.get("JOB_LABEL") or ("BatchQueue" if info.get("mode") == "queue" else "RenderJob")
                    safe_lbl = sanitize_label(str(raw_lbl), "RenderJob")
                    self._send_json(
                        {
                            "filename": f"Blender_Render_Studio_{safe_lbl}.ipynb",
                            "content": json.dumps(nb, indent=2, ensure_ascii=False),
                            "warnings": info.get("warnings", []),
                            "quick_config": info.get("QUICK_CONFIG", ""),
                        }
                    )
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/export-script":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    shell = "sh" if str(data.get("shell", "bat")).lower() == "sh" else "bat"
                    post_act = str(data.get("post_action") or "none")
                    content = generate_batch_script(jobs, shell=shell, post_action=post_act)
                    self._send_json({"filename": f"render_queue.{shell}", "content": content})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/start-local":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    post_action = str(data.get("post_action") or "none")
                    _begin_local_render(jobs, post_action=post_action)
                    self._send_json({"ok": True, "jobs": len(jobs)})
                except RuntimeError as ce:
                    self._send_json({"error": str(ce)}, HTTPStatus.CONFLICT)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/pause":
                state.pause_event.set()
                with state.lock:
                    state.paused = True
                self._send_json({"ok": True})
            elif path == "/api/resume":
                state.pause_event.clear()
                with state.lock:
                    state.paused = False
                self._send_json({"ok": True})
            elif path == "/api/stop":
                state.pause_event.clear()
                state.cancel_event.set()
                self._send_json({"ok": True})
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    # Restore saved LAN toggle if host booted cleanly with lan_enabled=True
    if shared_state is None and not lan_mode:
        boot_cfg = load_desktop_settings(state_dir=state.store.state_dir)
        if boot_cfg.get("lan_enabled"):
            try:
                _start_lan_live(
                    req_port=boot_cfg.get("lan_port"),
                    read_only=bool(boot_cfg.get("lan_read_only")),
                )
            except Exception:
                pass

    class _StudioHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = sys.platform != "win32"

    bind_host = "0.0.0.0" if lan_mode else "127.0.0.1"
    try:
        srv: ThreadingHTTPServer = _StudioHTTPServer((bind_host, port), Handler)
    except OSError:
        srv = _StudioHTTPServer((bind_host, 0), Handler)
    setattr(srv, "lan_pin", lan_pin)
    setattr(srv, "lan_mode", lan_mode)
    return srv


def serve_ui(port: int = 8765, open_browser: bool = True, lan_mode: bool = False) -> None:
    server = create_server(port=port, lan_mode=lan_mode)
    actual_port = server.server_address[1]
    local_url = f"http://127.0.0.1:{actual_port}"
    lan_pin = getattr(server, "lan_pin", "")
    if lan_mode:
        lan_ip = _get_lan_ip()
        print("rak-render UI (LAN MODE) active!", flush=True)
        print(f" - Local PC    : {local_url}/?pin={lan_pin}", flush=True)
        print(f" - Phone/Wi-Fi : http://{lan_ip}:{actual_port}/?pin={lan_pin}", flush=True)
        print(f" - LAN PIN     : {lan_pin}", flush=True)
        open_url = f"{local_url}/?pin={lan_pin}"
    else:
        print(f"rak-render v{__version__} running at: {local_url}", flush=True)
        open_url = local_url
    print("Press Ctrl+C to stop the server.", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(open_url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down rak-render UI...", flush=True)
    finally:
        server.server_close()

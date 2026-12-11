from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import APP_NAME, __version__
from .bridge import load_desktop_settings, save_desktop_settings
from .environment import scan_blend_folder
from .web_ui import create_server


_DEFAULT_STATE_DIR = os.path.abspath(os.path.expanduser("~/.blender-render-studio"))
_DIALOG_FILE_TYPES: Tuple[str, ...] = (
    "Blender Files (*.blend)",
    "Blender and Scripts (*.blend;*.exe;*.py)",
    "All files (*.*)",
)


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


_EDGE_TO_SC_SIZE: Dict[str, int] = {
    "w": 1,
    "e": 2,
    "n": 3,
    "nw": 4,
    "ne": 5,
    "s": 6,
    "sw": 7,
    "se": 8,
}


def _configure_win32_libs() -> Tuple[Any, Any]:
    if sys.platform != "win32":
        return None, None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetActiveWindow.argtypes = []
    user32.GetActiveWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.ReleaseCapture.argtypes = []
    user32.ReleaseCapture.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL

    dwmapi = None
    try:
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    except Exception:
        dwmapi = None
    return user32, dwmapi


_user32, _dwmapi = _configure_win32_libs()


def _log_desktop_diag(msg: str, state_dir: Optional[str] = None) -> None:
    """Append desktop startup or dialog diagnostics cleanly for offline troubleshooting."""
    try:
        root = os.path.abspath(os.path.expanduser(state_dir or _DEFAULT_STATE_DIR))
        os.makedirs(root, exist_ok=True)
        log_path = os.path.join(root, "desktop_startup.log")
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {msg.rstrip()}\n")
    except Exception:
        pass


def _find_edge_exe() -> Optional[str]:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def _build_edge_app_cmd(edge_exe: str, url: str, state_dir: Optional[str] = None) -> List[str]:
    """Build isolated Edge --app launch command so Edge stays attached to its own PID."""
    root = os.path.abspath(os.path.expanduser(state_dir or _DEFAULT_STATE_DIR))
    profile_dir = os.path.join(root, "edge_app_profile")
    return [
        edge_exe,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
    ]


def _default_dialog_dir() -> str:
    """Return a valid existing initial folder for Windows native file/folder dialogs."""
    candidates = [
        os.path.expanduser("~"),
        os.environ.get("USERPROFILE") or "",
        "C:\\",
        os.getcwd(),
    ]
    for cand in candidates:
        if cand and os.path.isdir(cand):
            return cand
    return ""


def _build_winforms_file_filter(title: str = "", file_kind: str = "") -> str:
    """Build WinForms-native pipe-delimited Filter string based on dialog purpose."""
    fk = (file_kind or "").strip().lower()
    tl = (title or "").lower()
    if fk == "exe" or "blender.exe" in tl:
        return "Blender Executable (blender.exe;*.exe)|blender.exe;*.exe|All Files (*.*)|*.*"
    if fk == "py" or ".py" in tl:
        return "Python Script (*.py)|*.py|All Files (*.*)|*.*"
    return "Blender Files (*.blend)|*.blend|Blender and Scripts (*.blend;*.exe;*.py)|*.blend;*.exe;*.py|All Files (*.*)|*.*"


def _get_winforms_instance(window: Any) -> Any:
    if window is None or sys.platform != "win32":
        return None
    try:
        import webview.platforms.winforms as wf  # type: ignore

        return wf.BrowserView.instances.get(window.uid)
    except Exception:
        return None


def _get_hwnd(window: Any, cached_hwnd: int = 0) -> int:
    if sys.platform != "win32":
        return 0
    inst = _get_winforms_instance(window)
    if inst is not None:
        try:
            hwnd = int(inst.Handle.ToInt64())
            if hwnd:
                return hwnd
        except Exception:
            pass
    if cached_hwnd:
        return int(cached_hwnd)
    if _user32 is not None:
        try:
            return int(_user32.GetActiveWindow() or 0)
        except Exception:
            return 0
    return 0


def _invoke_on_ui(inst: Any, fn: Callable[[], None]) -> bool:
    """Run callable on WinForms STA UI thread when available."""
    if inst is None or getattr(inst, "IsDisposed", False):
        return False
    try:
        if getattr(inst, "InvokeRequired", False):
            from System import Action  # type: ignore

            inst.Invoke(Action(fn))
        else:
            fn()
        return True
    except Exception:
        return False


def _show_winforms_dialog(
    mode: str,
    inst: Any = None,
    title: str = "",
    file_kind: str = "",
    state_dir: Optional[str] = None,
) -> Optional[str]:
    """Show WinForms OpenFileDialog/Folder dialog on a guaranteed STA thread.

    Returns:
      - non-empty string: selected path
      - "": dialog opened cleanly and user clicked Cancel
      - None: WinForms unavailable or errored -> caller should fall back
    """
    if sys.platform != "win32":
        return None
    try:
        import clr  # type: ignore

        clr.AddReference("System.Windows.Forms")
        import System.Windows.Forms as WinForms  # type: ignore
        from System import Action  # type: ignore
        from System.Threading import ApartmentState, Thread, ThreadStart  # type: ignore
    except Exception as exc:
        _log_desktop_diag(f"WinForms dialog import unavailable ({mode}): {exc}", state_dir=state_dir)
        return None

    initial_dir = _default_dialog_dir()
    outcome: Dict[str, Optional[str]] = {"path": None}

    def _run(owner: Any) -> None:
        try:
            if mode == "file":
                dlg = WinForms.OpenFileDialog()
                dlg.Title = title or "Select File"
                if initial_dir:
                    dlg.InitialDirectory = initial_dir
                dlg.Filter = _build_winforms_file_filter(title, file_kind)
                dlg.RestoreDirectory = True
                dlg.CheckFileExists = True
                dlg.Multiselect = False
                dr = dlg.ShowDialog(owner) if owner is not None else dlg.ShowDialog()
                outcome["path"] = str(dlg.FileName or "") if dr == WinForms.DialogResult.OK else ""
                return

            folder_title = title or "Select Folder"
            try:
                import webview.platforms.winforms as wf  # type: ignore

                res = wf.OpenFolderDialog.show(owner, initial_dir or None, False, folder_title)
                if res and isinstance(res, (list, tuple)):
                    outcome["path"] = str(res[0] or "")
                elif res:
                    outcome["path"] = str(res)
                else:
                    outcome["path"] = ""
                return
            except Exception as folder_exc:
                _log_desktop_diag(
                    f"OpenFolderDialog failed, falling back to FolderBrowserDialog: {folder_exc}",
                    state_dir=state_dir,
                )

            fbd = WinForms.FolderBrowserDialog()
            fbd.Description = folder_title
            if initial_dir:
                fbd.SelectedPath = initial_dir
            fbd.ShowNewFolderButton = True
            dr = fbd.ShowDialog(owner) if owner is not None else fbd.ShowDialog()
            outcome["path"] = str(fbd.SelectedPath or "") if dr == WinForms.DialogResult.OK else ""
        except Exception as run_exc:
            _log_desktop_diag(
                f"WinForms dialog execution error ({mode}): {run_exc}\n{traceback.format_exc()}",
                state_dir=state_dir,
            )
            outcome["path"] = None

    try:
        has_valid_inst = inst is not None and not getattr(inst, "IsDisposed", False)
        if has_valid_inst:
            if getattr(inst, "InvokeRequired", False):
                inst.Invoke(Action(lambda: _run(inst)))
            else:
                _run(inst)
        else:
            t = Thread(ThreadStart(lambda: _run(None)))
            t.SetApartmentState(ApartmentState.STA)
            t.Start()
            t.Join()
    except Exception as dispatch_exc:
        _log_desktop_diag(
            f"WinForms STA dispatch error ({mode}): {dispatch_exc}\n{traceback.format_exc()}",
            state_dir=state_dir,
        )
        return None

    return outcome["path"]


def _apply_win11_rounded_corners(hwnd: int) -> None:
    if not hwnd or sys.platform != "win32" or _dwmapi is None:
        return
    try:
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        pref = ctypes.c_int(2)
        _dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def _get_monitor_work_area(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    if not hwnd or sys.platform != "win32" or _user32 is None:
        return None
    try:
        mon = _user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if _user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            r = mi.rcWork
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        pass
    return None


class DesktopWindowAPI:
    """JS bridge for native frameless window chrome controls (Windows + WebView2)."""

    def __init__(self, win_ref: Dict[str, Any]) -> None:
        self._win_ref = win_ref
        self.maximized = False
        self._restore_rect: Optional[Tuple[int, int, int, int]] = None

    def is_desktop(self) -> bool:
        return True

    def get_maximized_state(self) -> Dict[str, bool]:
        return {"maximized": self.maximized}

    def minimize(self) -> bool:
        w = self._win_ref.get("win")
        if w is not None:
            try:
                w.minimize()
                return True
            except Exception:
                pass
        return False

    def close(self) -> bool:
        w = self._win_ref.get("win")
        if w is not None:
            try:
                w.destroy()
                return True
            except Exception:
                pass
        return False

    def toggle_maximize(self) -> Dict[str, bool]:
        w = self._win_ref.get("win")
        if w is None:
            return {"maximized": self.maximized}

        cached_hwnd = int(self._win_ref.get("hwnd") or 0)
        hwnd = _get_hwnd(w, cached_hwnd=cached_hwnd)
        if sys.platform != "win32" or not hwnd or _user32 is None:
            try:
                if self.maximized:
                    w.restore()
                    self.maximized = False
                else:
                    w.maximize()
                    self.maximized = True
            except Exception:
                pass
            return {"maximized": self.maximized}

        swp_flags = 0x0044  # SWP_NOZORDER | SWP_SHOWWINDOW
        inst = _get_winforms_instance(w)

        def _set_pos(px: int, py: int, pw: int, ph: int) -> None:
            if not _invoke_on_ui(
                inst,
                lambda: _user32.SetWindowPos(wintypes.HWND(hwnd), None, px, py, pw, ph, swp_flags),
            ):
                _user32.SetWindowPos(wintypes.HWND(hwnd), None, px, py, pw, ph, swp_flags)

        if not self.maximized:
            cur = _RECT()
            if _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(cur)):
                self._restore_rect = (
                    int(cur.left),
                    int(cur.top),
                    max(400, int(cur.right - cur.left)),
                    max(300, int(cur.bottom - cur.top)),
                )
            work = _get_monitor_work_area(hwnd)
            if work:
                wl, wt, wr, wb = work
                _set_pos(wl, wt, wr - wl, wb - wt)
                self.maximized = True
        else:
            if self._restore_rect:
                rx, ry, rw, rh = self._restore_rect
                _set_pos(rx, ry, rw, rh)
            self.maximized = False

        return {"maximized": self.maximized}

    def _dispatch_syscommand(self, cmd: int) -> bool:
        w = self._win_ref.get("win")
        cached_hwnd = int(self._win_ref.get("hwnd") or 0)
        hwnd = _get_hwnd(w, cached_hwnd=cached_hwnd)
        if sys.platform != "win32" or not hwnd or _user32 is None:
            return False

        # Bail out cleanly if user already released the primary mouse button
        if (_user32.GetAsyncKeyState(0x01) & 0x8000) == 0:
            return False

        def _fire() -> None:
            _user32.ReleaseCapture()
            _user32.PostMessageW(wintypes.HWND(hwnd), 0x0112, cmd, 0)

        inst = _get_winforms_instance(w)
        if _invoke_on_ui(inst, _fire):
            return True

        _fire()
        return True

    def start_drag(self) -> Dict[str, Any]:
        w = self._win_ref.get("win")
        cached_hwnd = int(self._win_ref.get("hwnd") or 0)
        hwnd = _get_hwnd(w, cached_hwnd=cached_hwnd)
        if sys.platform != "win32" or not hwnd or _user32 is None:
            return {"started": False, "maximized": self.maximized}

        if (_user32.GetAsyncKeyState(0x01) & 0x8000) == 0:
            return {"started": False, "maximized": self.maximized}

        if self.maximized:
            work = _get_monitor_work_area(hwnd)
            rw, rh = (1120, 660)
            if self._restore_rect:
                _, _, rw, rh = self._restore_rect
            pt = _POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            if work:
                wl, wt, wr, wb = work
                nx = max(wl, min(int(pt.x - rw * 0.45), wr - rw))
                ny = max(wt, min(int(pt.y - 16), wb - rh))
            else:
                nx = int(pt.x - rw * 0.45)
                ny = max(0, int(pt.y - 16))
            inst = _get_winforms_instance(w)
            if not _invoke_on_ui(
                inst,
                lambda: _user32.SetWindowPos(wintypes.HWND(hwnd), None, nx, ny, rw, rh, 0x0044),
            ):
                _user32.SetWindowPos(wintypes.HWND(hwnd), None, nx, ny, rw, rh, 0x0044)
            self.maximized = False

        ok = self._dispatch_syscommand(0xF012)  # SC_MOVE + HTCAPTION
        return {"started": ok, "maximized": self.maximized}

    def start_resize(self, edge: str) -> bool:
        if self.maximized:
            return False
        code = _EDGE_TO_SC_SIZE.get(str(edge or "").lower())
        if not code:
            return False
        return self._dispatch_syscommand(0xF000 + code)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} Desktop v{__version__}")
    parser.add_argument("--port", type=int, default=8765, help="Local HTTP port (default 8765)")
    parser.add_argument("--check-startup", action="store_true", help="Smoke-test server startup and exit")
    args = parser.parse_args(argv)

    win_ref: Dict[str, Any] = {"win": None, "webview_mod": None, "proc": None, "hwnd": 0}
    srv_ref: Dict[str, Any] = {"srv": None}
    desktop_api = DesktopWindowAPI(win_ref)

    def _shutdown_for_update() -> None:
        w = win_ref.get("win")
        p = win_ref.get("proc")
        s = srv_ref.get("srv")
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
        elif p is not None:
            try:
                p.terminate()
            except Exception:
                pass
        elif s is not None:
            threading.Thread(target=s.shutdown, daemon=True).start()

    def _reset_window() -> None:
        w = win_ref.get("win")
        if w is not None:
            try:
                desktop_api.maximized = False
                w.resize(1120, 660)
            except Exception:
                pass

    def _native_picker(mode: str, title: str = "", file_kind: str = "") -> Optional[str]:
        if sys.platform == "win32":
            inst = _get_winforms_instance(win_ref.get("win"))
            return _show_winforms_dialog(
                mode,
                inst=inst,
                title=title,
                file_kind=file_kind,
                state_dir=_DEFAULT_STATE_DIR,
            )

        w = win_ref.get("win")
        wv = win_ref.get("webview_mod")
        if w is not None and wv is not None:
            try:
                init_dir = _default_dialog_dir()
                if mode == "file":
                    dlg = wv.FileDialog.OPEN if hasattr(wv, "FileDialog") else wv.OPEN_DIALOG
                    res = w.create_file_dialog(
                        dlg,
                        directory=init_dir,
                        allow_multiple=False,
                        file_types=_DIALOG_FILE_TYPES,
                    )
                else:
                    dlg = wv.FileDialog.FOLDER if hasattr(wv, "FileDialog") else wv.FOLDER_DIALOG
                    res = w.create_file_dialog(dlg, directory=init_dir)
                if res and isinstance(res, (list, tuple)):
                    return str(res[0] or "")
                return str(res) if res else ""
            except Exception as exc:
                _log_desktop_diag(f"Non-Windows native picker failed ({mode}): {exc}", state_dir=_DEFAULT_STATE_DIR)
        return None

    srv = create_server(
        port=args.port,
        lan_mode=False,
        desktop_mode=True,
        native_picker=_native_picker,
        on_update_exit=_shutdown_for_update,
        on_reset_window=_reset_window,
    )
    srv_ref["srv"] = srv
    actual_port = srv.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    if args.check_startup:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{actual_port}/api/status", timeout=5) as r:
                snap = json.loads(r.read().decode("utf-8"))
            print(
                json.dumps(
                    {
                        "ok": bool(snap.get("desktop_mode")),
                        "app": snap.get("app_name", APP_NAME),
                        "version": snap.get("version"),
                        "port": actual_port,
                    }
                ),
                flush=True,
            )
            return 0 if snap.get("desktop_mode") else 1
        finally:
            srv.shutdown()
            srv.server_close()

    try:
        import webview  # type: ignore
        from webview.dom import DOMEventHandler  # type: ignore

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        wv_storage = os.path.join(_DEFAULT_STATE_DIR, "webview2_data")
        os.makedirs(wv_storage, exist_ok=True)

        cfg = load_desktop_settings()
        geom = cfg.get("window_geometry") or {}
        w_init = max(820, int(geom.get("width") or 1180))
        h_init = max(540, int(geom.get("height") or 680))
        x_init = geom.get("x")
        y_init = geom.get("y")
        bg_hex = "#141413" if cfg.get("theme") == "dark" else "#F5F5F2"

        win_ref["webview_mod"] = webview
        win_kwargs: Dict[str, Any] = {
            "js_api": desktop_api,
            "width": w_init,
            "height": h_init,
            "min_size": (820, 540),
            "frameless": True,
            "easy_drag": False,
            "shadow": True,
            "background_color": bg_hex,
        }
        if isinstance(x_init, int) and isinstance(y_init, int) and -50 <= x_init <= 4000 and -50 <= y_init <= 2500:
            win_kwargs["x"] = x_init
            win_kwargs["y"] = y_init

        window = webview.create_window(f"{APP_NAME} v{__version__}", url, **win_kwargs)
        win_ref["win"] = window

        def _handle_drop(e: Dict[str, Any]) -> None:
            files = (e.get("dataTransfer") or {}).get("files") or []
            paths: List[str] = []
            for item in files:
                fp = str(item.get("pywebviewFullPath") or "").strip()
                if not fp:
                    continue
                if os.path.isdir(fp):
                    paths.extend(scan_blend_folder(fp, recursive=False))
                elif fp.lower().endswith(".blend") and os.path.isfile(fp):
                    paths.append(fp)
            if paths:
                window.evaluate_js(f"window.__onNativeDrop && window.__onNativeDrop({json.dumps(paths)})")

        def _on_loaded() -> None:
            try:
                hwnd = _get_hwnd(window)
                if hwnd:
                    win_ref["hwnd"] = hwnd
                _apply_win11_rounded_corners(hwnd)
            except Exception:
                pass
            try:
                window.dom.document.events.drop += DOMEventHandler(_handle_drop, True, False)
            except Exception:
                pass

        def _on_closing() -> None:
            try:
                if desktop_api.maximized:
                    return
                save_desktop_settings(
                    {
                        "window_geometry": {
                            "width": max(820, int(window.width)),
                            "height": max(540, int(window.height)),
                            "x": int(window.x),
                            "y": int(window.y),
                        }
                    }
                )
            except Exception:
                pass

        window.events.loaded += _on_loaded
        window.events.closing += _on_closing
        webview.start(gui="edgechromium", private_mode=False, storage_path=wv_storage)
    except Exception as exc:
        _log_desktop_diag(
            f"pywebview start failed, switching to browser fallback: {exc}\n{traceback.format_exc()}",
            state_dir=_DEFAULT_STATE_DIR,
        )
        win_ref["win"] = None
        win_ref["webview_mod"] = None
        win_ref["hwnd"] = 0

        edge = _find_edge_exe()
        if edge:
            cmd = _build_edge_app_cmd(edge, url, state_dir=_DEFAULT_STATE_DIR)
            for arg in cmd:
                if arg.startswith("--user-data-dir="):
                    os.makedirs(arg.split("=", 1)[1], exist_ok=True)
            t0 = time.monotonic()
            proc = subprocess.Popen(cmd)
            win_ref["proc"] = proc
            try:
                proc.wait()
                if (time.monotonic() - t0) < 3.0:
                    _log_desktop_diag(
                        "Edge launcher exited early (<3s); keeping local HTTP server alive.",
                        state_dir=_DEFAULT_STATE_DIR,
                    )
                    th.join()
            except KeyboardInterrupt:
                pass
        else:
            webbrowser.open(url)
            try:
                th.join()
            except KeyboardInterrupt:
                pass
    finally:
        srv.shutdown()
        srv.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

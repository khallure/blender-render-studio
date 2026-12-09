from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from typing import Any, Dict, List, Optional

from . import __version__
from .environment import scan_blend_folder
from .web_ui import create_server


def _find_edge_exe() -> Optional[str]:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=f"Blender Render Studio Desktop v{__version__}")
    parser.add_argument("--port", type=int, default=8765, help="Port HTTP lokal (default 8765)")
    parser.add_argument("--check-startup", action="store_true", help="Smoke-test server startup lalu keluar")
    args = parser.parse_args(argv)

    win_ref: Dict[str, Any] = {"win": None, "webview_mod": None, "proc": None}
    srv_ref: Dict[str, Any] = {"srv": None}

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

    def _native_picker(mode: str) -> str:
        w = win_ref.get("win")
        wv = win_ref.get("webview_mod")
        if w is not None and wv is not None:
            try:
                if mode == "file":
                    dlg = wv.FileDialog.OPEN if hasattr(wv, "FileDialog") else wv.OPEN_DIALOG
                    res = w.create_file_dialog(
                        dlg,
                        allow_multiple=False,
                        file_types=("Blender Files (*.blend)", "All files (*.*)"),
                    )
                else:
                    dlg = wv.FileDialog.FOLDER if hasattr(wv, "FileDialog") else wv.FOLDER_DIALOG
                    res = w.create_file_dialog(dlg)
                if res and isinstance(res, (list, tuple)):
                    return str(res[0])
                return str(res) if res else ""
            except Exception:
                pass
        return ""

    srv = create_server(
        port=args.port,
        lan_mode=False,
        desktop_mode=True,
        native_picker=_native_picker,
        on_update_exit=_shutdown_for_update,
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

        win_ref["webview_mod"] = webview
        window = webview.create_window(
            f"Blender Render Studio v{__version__}",
            url,
            width=1240,
            height=840,
            min_size=(960, 640),
            background_color="#161616",
        )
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
                window.dom.document.events.drop += DOMEventHandler(_handle_drop, True, False)
            except Exception:
                pass

        window.events.loaded += _on_loaded
        webview.start(gui="edgechromium")
    except Exception:
        edge = _find_edge_exe()
        if edge:
            proc = subprocess.Popen([edge, f"--app={url}"])
            win_ref["proc"] = proc
            try:
                proc.wait()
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

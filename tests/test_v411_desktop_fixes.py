import inspect
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import render_studio.desktop_app as desktop_mod
from render_studio import __version__
from render_studio.bridge import load_desktop_settings
from render_studio.web_ui import create_server


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PYWEBVIEW_FILTER_RE = re.compile(r"^[\w ]+\(\*(?:\.(?:\w+|\*))*(?:;\*(?:\.(?:\w+|\*))*)*\)$")


class TestV411DesktopFixes(unittest.TestCase):
    def test_version_and_winforms_file_filters(self) -> None:
        self.assertEqual(__version__, "5.0.1")

        f_blend = desktop_mod._build_winforms_file_filter("Select Blender File (.blend)", "blend")
        self.assertEqual(
            f_blend,
            "Blender Files (*.blend)|*.blend|Blender and Scripts (*.blend;*.exe;*.py)|*.blend;*.exe;*.py|All Files (*.*)|*.*",
        )
        self.assertEqual(len(f_blend.split("|")) % 2, 0)

        f_exe = desktop_mod._build_winforms_file_filter("Select blender.exe", "exe")
        self.assertTrue(f_exe.startswith("Blender Executable (blender.exe;*.exe)|blender.exe;*.exe|"))
        self.assertEqual(len(f_exe.split("|")) % 2, 0)

        f_py = desktop_mod._build_winforms_file_filter("Select prep.py", "py")
        self.assertTrue(f_py.startswith("Python Script (*.py)|*.py|"))
        self.assertEqual(len(f_py.split("|")) % 2, 0)

    def test_non_windows_file_types_match_pywebview_grammar(self) -> None:
        self.assertGreaterEqual(len(desktop_mod._DIALOG_FILE_TYPES), 2)
        for ft in desktop_mod._DIALOG_FILE_TYPES:
            self.assertNotIn("/", ft)
            self.assertRegex(ft, _PYWEBVIEW_FILTER_RE)
        try:
            from webview.util import parse_file_type  # type: ignore

            for ft in desktop_mod._DIALOG_FILE_TYPES:
                desc, exts = parse_file_type(ft)
                self.assertTrue(desc)
                self.assertTrue(exts)
        except ImportError:
            pass

    def test_desktop_settings_64bit_hwnd_and_edge_fallback_cmd(self) -> None:
        src = inspect.getsource(desktop_mod)
        self.assertIn('webview.settings["ALLOW_DOWNLOADS"] = True', src)
        self.assertIn('webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True', src)
        self.assertIn("ToInt64()", src)
        self.assertNotIn("ToInt32()", src)

        with tempfile.TemporaryDirectory() as tmp:
            cmd = desktop_mod._build_edge_app_cmd(r"C:\Edge\msedge.exe", "http://127.0.0.1:8765/", state_dir=tmp)
            self.assertEqual(cmd[0], r"C:\Edge\msedge.exe")
            self.assertIn("--app=http://127.0.0.1:8765/", cmd)
            expected_prof = os.path.join(os.path.abspath(tmp), "edge_app_profile")
            self.assertIn(f"--user-data-dir={expected_prof}", cmd)
            self.assertIn("--new-window", cmd)

    def test_picker_fallback_contract_cancel_vs_none_vs_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Explicit Cancel ("") from native_picker must NOT fall back to tkinter/subprocess
            with mock.patch("render_studio.web_ui._pick_via_subprocess") as sub_mock:
                srv = create_server(port=0, state_dir=tmp, desktop_mode=True, native_picker=lambda mode: "")
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/pick-file",
                        data=b"{}",
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5) as r:
                        self.assertEqual(json.loads(r.read().decode("utf-8"))["path"], "")
                    sub_mock.assert_not_called()
                finally:
                    srv.shutdown()
                    srv.server_close()

            # 2) native_picker returning None falls back cleanly (subprocess non-frozen & TkWorker frozen)
            with mock.patch("render_studio.web_ui._pick_via_subprocess", return_value=r"C:\fallback\shot.blend") as sub_mock:
                seen_args = []

                def _picker_none(mode: str, title: str = "", file_kind: str = ""):
                    seen_args.append((mode, title, file_kind))
                    return None

                srv = create_server(port=0, state_dir=tmp, desktop_mode=True, native_picker=_picker_none)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/pick-file",
                        data=json.dumps({"title": "Select blender.exe", "kind": "exe"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5) as r:
                        self.assertEqual(json.loads(r.read().decode("utf-8"))["path"], r"C:\fallback\shot.blend")
                    self.assertEqual(seen_args, [("file", "Select blender.exe", "exe")])
                    sub_mock.assert_called_once_with("file", title="Select blender.exe", file_kind="exe")
                finally:
                    srv.shutdown()
                    srv.server_close()

            # 3) native_picker raising falls back to _TK_PICKER when frozen=True, and both failing returns HTTP 500
            with mock.patch.object(sys, "frozen", True, create=True):
                with mock.patch("render_studio.web_ui._TK_PICKER.pick", return_value=r"D:\Frozen\Out"):
                    srv = create_server(
                        port=0,
                        state_dir=tmp,
                        desktop_mode=True,
                        native_picker=lambda mode: (_ for _ in ()).throw(RuntimeError("native dead")),
                    )
                    port = srv.server_address[1]
                    th = threading.Thread(target=srv.serve_forever, daemon=True)
                    th.start()
                    try:
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/pick-folder",
                            data=b"{}",
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req, timeout=5) as r:
                            self.assertEqual(json.loads(r.read().decode("utf-8"))["path"], r"D:\Frozen\Out")
                    finally:
                        srv.shutdown()
                        srv.server_close()

                with mock.patch("render_studio.web_ui._TK_PICKER.pick", side_effect=RuntimeError("tk failed")):
                    srv = create_server(
                        port=0,
                        state_dir=tmp,
                        desktop_mode=True,
                        native_picker=lambda mode: None,
                    )
                    port = srv.server_address[1]
                    th = threading.Thread(target=srv.serve_forever, daemon=True)
                    th.start()
                    try:
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/pick-file",
                            data=b"{}",
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with self.assertRaises(urllib.error.HTTPError) as ctx:
                            urllib.request.urlopen(req, timeout=5)
                        self.assertEqual(ctx.exception.code, 500)
                        err_body = json.loads(ctx.exception.read().decode("utf-8"))
                        self.assertIn("Could not open system dialog", err_body["error"])
                        ctx.exception.close()
                    finally:
                        srv.shutdown()
                        srv.server_close()

    def test_web_ui_headers_parse_text_and_window_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            srv = create_server(port=0, state_dir=tmp, desktop_mode=True)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                for ep in ("/", "/ui/app.js", "/ui/styles.css"):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        self.assertEqual(r.headers.get("Cache-Control"), "no-store")

                # Parse .txt queue format
                pt_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/queue/parse-text",
                    data=json.dumps({"text": r"ShotA :: C:\a.blend => C:\out"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(pt_req, timeout=5) as r:
                    res = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(res["ok"])
                    self.assertEqual(len(res["jobs"]), 1)
                    self.assertEqual(res["jobs"][0]["label"], "ShotA")
                    self.assertEqual(res["jobs"][0]["input"], r"C:\a.blend")
                    self.assertEqual(res["jobs"][0]["output"], r"C:\out")

                # Bad .txt queue format returns 400
                bad_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/queue/parse-text",
                    data=json.dumps({"text": "not a valid queue line"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req, timeout=5)
                self.assertEqual(ctx.exception.code, 400)
                ctx.exception.close()

                # Window reset saves 1120x660
                rst_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/window/reset",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(rst_req, timeout=5) as r:
                    self.assertTrue(json.loads(r.read().decode("utf-8"))["ok"])
                cfg = load_desktop_settings(state_dir=tmp)
                self.assertEqual(cfg["theme"], "light")
                self.assertEqual(cfg["window_geometry"], {"width": 1120, "height": 660, "x": None, "y": None})
            finally:
                srv.shutdown()
                srv.server_close()

    def test_frontend_palette_downloads_and_file_inputs(self) -> None:
        with open(os.path.join(REPO_ROOT, "render_studio", "ui", "app.js"), "r", encoding="utf-8") as fh:
            js = fh.read()
        self.assertIn("togglePalette('${escHtml(j.id)}', event)", js)
        self.assertIn("function togglePalette(id, ev)", js)
        self.assertIn("if (ev) ev.stopPropagation();", js)
        self.assertIn("function _triggerBlobDownload(blob, filename)", js)
        self.assertIn("URL.revokeObjectURL(objUrl)", js)
        self.assertIn("60000", js)
        self.assertIn("/api/queue/parse-text", js)

        with open(os.path.join(REPO_ROOT, "render_studio", "ui", "index.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('id="hiddenQueueFileInput" type="file" accept=".json,.txt" class="sr-file-input"', html)
        self.assertIn('id="hiddenBackupFileInput" type="file" accept=".json" class="sr-file-input"', html)

        with open(os.path.join(REPO_ROOT, "render_studio", "ui", "styles.css"), "r", encoding="utf-8") as fh:
            css = fh.read()
        self.assertIn(".sr-file-input", css)


if __name__ == "__main__":
    unittest.main()

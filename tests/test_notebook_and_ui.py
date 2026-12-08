import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from render_studio.web_ui import create_server


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestNotebookCliAndUi(unittest.TestCase):
    def test_colab_notebook_valid_json_and_python_ast(self) -> None:
        nb_path = os.path.join(REPO_ROOT, "Blender_Render_Studio.ipynb")
        self.assertTrue(os.path.isfile(nb_path))
        with open(nb_path, "r", encoding="utf-8") as fh:
            nb = json.load(fh)
        self.assertGreaterEqual(len(nb["cells"]), 3)
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        self.assertGreaterEqual(len(code_cells), 2)
        for c in code_cells:
            src = "".join(c["source"])
            ast.parse(src)
            if "run_from_colab_form" in src:
                self.assertIn("MAX_CRASH_RETRIES", src)
                self.assertIn("TELEGRAM_BOT_TOKEN", src)

    def test_web_ui_v2_endpoints_and_lan_pin_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Standard local UI + v2 endpoints
            srv = create_server(port=0, state_dir=tmp)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    html = r.read().decode("utf-8")
                    self.assertIn("Blender Render Studio", html)

                for ep in ("/api/doctor", "/api/hardware", "/api/status", "/api/session", "/api/history", "/api/notifier"):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        data = json.loads(r.read().decode("utf-8"))
                        self.assertIsInstance(data, dict)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/logs.txt", timeout=5) as r:
                    self.assertEqual(r.status, 200)

                # Test Blender Addon bridge queue append & consume
                app_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/queue/append",
                    data=json.dumps({"label": "FromAddon", "input": r"C:\a.blend", "output": r"C:\out"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(app_req, timeout=5) as r:
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["queued"], 1)

                con_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/queue/consume-external",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(con_req, timeout=5) as r:
                    items = json.loads(r.read().decode("utf-8"))["items"]
                    self.assertEqual(items[0]["label"], "FromAddon")

                # Test folder scan endpoint
                open(os.path.join(tmp, "scene_z.blend"), "w", encoding="utf-8").close()
                scan_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scan-folder",
                    data=json.dumps({"folder": tmp}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(scan_req, timeout=5) as r:
                    sc = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(sc["files"]), 1)

                # Test script export endpoint
                exp_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/export-script",
                    data=json.dumps(
                        {
                            "shell": "bat",
                            "post_action": "sleep",
                            "jobs": [{"input": r"C:\x.blend", "output": r"C:\out", "label": "X"}],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(exp_req, timeout=5) as r:
                    ex = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(ex["filename"], "render_queue.bat")
                    self.assertIn("SetSuspendState", ex["content"])

                # Test colab-config
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/colab-config",
                    data=json.dumps(
                        {
                            "input": "https://drive.google.com/file/d/19_597xpREeG7FmxXLuD-5s13fCOMkbf6/view",
                            "output": "https://drive.google.com/drive/folders/1D_O_KoRejpA2H-qAKZgQeKgXvUrN-fTj",
                            "preset": "opsi_a_studio",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    cd = json.loads(r.read().decode("utf-8"))
                    self.assertIn("colab.research.google.com", cd["colab_url"])
                    self.assertEqual(cd["INPUT_BLEND"], "https://drive.google.com/file/d/19_597xpREeG7FmxXLuD-5s13fCOMkbf6/view")
            finally:
                srv.shutdown()
                srv.server_close()

            # 2) LAN PIN Gate enforcement
            lan_srv = create_server(port=0, lan_mode=True, state_dir=tmp, pin="4321")
            lport = lan_srv.server_address[1]
            lth = threading.Thread(target=lan_srv.serve_forever, daemon=True)
            lth.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{lport}/api/status", timeout=5)
                self.assertEqual(ctx.exception.code, 401)
                ctx.exception.close()

                authed = urllib.request.Request(
                    f"http://127.0.0.1:{lport}/api/status",
                    headers={"X-BRS-Pin": "4321"},
                )
                with urllib.request.urlopen(authed, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["version"], "2.0.0")
            finally:
                lan_srv.shutdown()
                lan_srv.server_close()

    def test_cli_doctor_and_colab_link(self) -> None:
        d = subprocess.run(
            [sys.executable, "-m", "render_studio.cli", "doctor", "--json"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        dj = json.loads(d.stdout)
        self.assertIn("gpu", dj)
        self.assertIn("blenders", dj)

        cl = subprocess.run(
            [
                sys.executable,
                "-m",
                "render_studio.cli",
                "colab-link",
                "--input",
                r"C:\test\scene.blend",
                "--output",
                r"C:\test\out",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        clj = json.loads(cl.stdout)
        self.assertEqual(clj["INPUT_BLEND"], "UPLOAD_LOKAL")
        self.assertEqual(clj["OUTPUT_FOLDER"], "DOWNLOAD_LOKAL")


if __name__ == "__main__":
    unittest.main()

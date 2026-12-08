import ast
import json
import os
import subprocess
import sys
import threading
import unittest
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

    def test_web_ui_endpoints(self) -> None:
        srv = create_server(port=0)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                self.assertEqual(r.status, 200)
                html = r.read().decode("utf-8")
                self.assertIn("Blender Render Studio", html)

            for ep in ("/api/doctor", "/api/status"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    data = json.loads(r.read().decode("utf-8"))
                    self.assertIsInstance(data, dict)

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

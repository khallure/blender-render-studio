import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from render_studio.updater import (
    check_for_updates,
    download_installer,
    is_newer_version,
    is_trusted_download_url,
    launch_installer_update,
    parse_semver,
)
from render_studio.web_ui import create_server


class _FakeStreamResp(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class TestUpdater(unittest.TestCase):
    def test_semver_and_trusted_urls(self) -> None:
        self.assertEqual(parse_semver("v3.1.0"), (3, 1, 0))
        self.assertEqual(parse_semver("3.2.5-beta1"), (3, 2, 5))
        self.assertTrue(is_newer_version("v3.2.0", "3.1.0"))
        self.assertFalse(is_newer_version("v3.1.0", "3.1.0"))
        self.assertFalse(is_newer_version("v3.0.9", "3.1.0"))

        self.assertTrue(
            is_trusted_download_url(
                "https://github.com/khallure/blender-render-studio/releases/download/v3.2.0/BlenderRenderStudio-Setup-3.2.0.exe"
            )
        )
        self.assertTrue(is_trusted_download_url("https://objects.githubusercontent.com/github-production-release-asset/123"))
        self.assertFalse(is_trusted_download_url("http://github.com/khallure/blender-render-studio/a.exe"))
        self.assertFalse(is_trusted_download_url("https://evil.test/BlenderRenderStudio-Setup-9.9.9.exe"))

    def test_check_for_updates_states(self) -> None:
        dl = "https://github.com/khallure/blender-render-studio/releases/download/v3.2.0/BlenderRenderStudio-Setup-3.2.0.exe"
        res_new = check_for_updates(
            current_version="3.1.0",
            fetch_json_fn=lambda url: {
                "tag_name": "v3.2.0",
                "html_url": "https://github.com/khallure/blender-render-studio/releases/tag/v3.2.0",
                "body": "Perbaikan UX",
                "assets": [{"name": "BlenderRenderStudio-Setup-3.2.0.exe", "size": 17000000, "browser_download_url": dl}],
            },
        )
        self.assertTrue(res_new["ok"])
        self.assertTrue(res_new["update_available"])
        self.assertEqual(res_new["latest_version"], "3.2.0")
        self.assertEqual(res_new["download_url"], dl)

        res_same = check_for_updates(
            current_version="3.1.0",
            fetch_json_fn=lambda url: {"tag_name": "v3.1.0", "assets": []},
        )
        self.assertTrue(res_same["ok"])
        self.assertFalse(res_same["update_available"])

        res_pending = check_for_updates(
            current_version="3.1.0",
            fetch_json_fn=lambda url: {"tag_name": "v3.2.0", "assets": []},
        )
        self.assertTrue(res_pending["ok"])
        self.assertFalse(res_pending["update_available"])
        self.assertTrue(res_pending["asset_pending"])

        def _raise_404(url):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))

        res_404 = check_for_updates(current_version="3.1.0", fetch_json_fn=_raise_404)
        self.assertTrue(res_404["ok"])
        self.assertFalse(res_404["update_available"])

        res_net = check_for_updates(
            current_version="3.1.0",
            fetch_json_fn=lambda url: (_ for _ in ()).throw(OSError("offline")),
        )
        self.assertFalse(res_net["ok"])
        self.assertFalse(res_net["update_available"])

    def test_download_and_launch_installer_dry_run(self) -> None:
        url = "https://github.com/khallure/blender-render-studio/releases/download/v3.2.0/BlenderRenderStudio-Setup-3.2.0.exe"
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                download_installer("https://evil.test/bad.exe", dest_dir=tmp)

            # Reject corrupt non-MZ payload
            with self.assertRaises(RuntimeError):
                download_installer(
                    url,
                    dest_dir=tmp,
                    min_bytes=10,
                    opener_fn=lambda u: _FakeStreamResp(b"NOT_AN_EXE_PAYLOAD"),
                )

            prog_calls = []
            payload = b"MZ" + b"\x90" * 512
            saved = download_installer(
                url,
                dest_dir=tmp,
                min_bytes=100,
                progress_cb=lambda d, t: prog_calls.append((d, t)),
                opener_fn=lambda u: _FakeStreamResp(payload),
            )
            self.assertTrue(os.path.isfile(saved))
            self.assertTrue(saved.endswith("BlenderRenderStudio-Setup-3.2.0.exe"))
            self.assertEqual(prog_calls[-1], (len(payload), len(payload)))

            cmd = launch_installer_update(saved, dry_run=True)
            self.assertEqual(cmd[0], os.path.abspath(saved))
            for flag in ("/SILENT", "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS", "/RELAUNCH=1"):
                self.assertIn(flag, cmd)

    def test_web_ui_update_endpoints_and_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            srv = create_server(port=0, state_dir=tmp, desktop_mode=True)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                    html = r.read().decode("utf-8")
                    self.assertIn('id="updateBanner"', html)
                    self.assertIn("Cek Update Aplikasi", html)
                    self.assertIn("Update Sekarang", html)

                mock_upd = {
                    "ok": True,
                    "current_version": "3.1.0",
                    "latest_version": "3.2.0",
                    "update_available": True,
                    "asset_pending": False,
                    "download_url": "https://github.com/khallure/blender-render-studio/releases/download/v3.2.0/BlenderRenderStudio-Setup-3.2.0.exe",
                    "asset_name": "BlenderRenderStudio-Setup-3.2.0.exe",
                    "asset_size": 17000000,
                    "release_url": "https://github.com/khallure/blender-render-studio/releases/tag/v3.2.0",
                    "notes": "Test",
                    "error": "",
                }
                with mock.patch("render_studio.web_ui.check_for_updates", return_value=mock_upd):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/update/check", timeout=5) as r:
                        cd = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(cd["update_available"])
                        self.assertEqual(cd["latest_version"], "3.2.0")

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/update/status", timeout=5) as r:
                    sd = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(sd["state"], "IDLE")
                    self.assertTrue(sd["info"]["update_available"])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()

import ast
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

from render_studio.bridge import (
    ACTIVE_QUEUE_FILENAME,
    BRIDGE_FOLDER_NAME,
    ensure_bridge_folder,
    load_desktop_settings,
    save_desktop_settings,
    scan_bridge_output_progress,
    stage_jobs_for_colab_bridge,
)
from render_studio.colab_entry import _resolve_bridge_manifest_jobs
from render_studio.config import GuardConfig, JobSpec, TargetSpec
from render_studio.environment import install_blender_addon_to_local_blenders
from render_studio.storage import (
    find_drive_bridge_folder,
    md5_file,
    read_drive_json_file,
    resolve_drive_rel_path,
    wait_for_drive_synced_file,
)
from render_studio.web_ui import create_server


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _FakeReq:
    def __init__(self, result):
        self._res = result

    def execute(self):
        return self._res


class _FakeFilesResource:
    def __init__(self, on_list=None, on_create=None, on_get_media=None):
        self._on_list = on_list
        self._on_create = on_create
        self._on_get_media = on_get_media

    def list(self, **kwargs):
        return _FakeReq(self._on_list(kwargs) if self._on_list else {"files": []})

    def create(self, **kwargs):
        return _FakeReq(self._on_create(kwargs) if self._on_create else {"id": "created_id", "name": "dir"})

    def get_media(self, **kwargs):
        return _FakeReq(self._on_get_media(kwargs) if self._on_get_media else b"{}")


class _FakeDriveService:
    def __init__(self, files_res):
        self._files = files_res

    def files(self):
        return self._files


class TestV3DesktopAndBridge(unittest.TestCase):
    def test_bridge_staging_idempotent_and_auto_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            drive_root = os.path.join(tmp, "GDrive_Root")
            local_src_dir = os.path.join(tmp, "local_proj")
            local_out_dir = os.path.join(tmp, "local_out")
            os.makedirs(drive_root, exist_ok=True)
            os.makedirs(local_src_dir, exist_ok=True)

            blend_p = os.path.join(local_src_dir, "hero_scene.blend")
            with open(blend_p, "wb") as fh:
                fh.write(b"BLENDER-v503_TEST_PAYLOAD" * 8)

            bridge_dir = ensure_bridge_folder(drive_root)
            self.assertEqual(os.path.basename(bridge_dir), BRIDGE_FOLDER_NAME)
            save_desktop_settings({"bridge_root": bridge_dir, "auto_mirror_to_local": True}, state_dir=state_dir)
            loaded = load_desktop_settings(state_dir=state_dir)
            self.assertEqual(loaded["bridge_root"], bridge_dir)
            self.assertTrue(loaded["auto_mirror_to_local"])

            job = JobSpec(
                tag="P1",
                label="Hero Scene",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", local_out_dir, local_out_dir),
                preset="opsi_a_studio",
                resolution_scale=75,
                custom_samples=64,
                guard=GuardConfig(enabled=True, max_crash_retries=3, on_job_error="stop"),
            )

            res1 = stage_jobs_for_colab_bridge([job], bridge_dir)
            self.assertTrue(res1["ok"])
            self.assertEqual(res1["staged_count"], 1)
            staged_blend = os.path.join(bridge_dir, "Jobs", "Hero_Scene", "input", "hero_scene.blend")
            self.assertTrue(os.path.isfile(staged_blend))
            manifest_p = os.path.join(bridge_dir, ACTIVE_QUEUE_FILENAME)
            self.assertTrue(os.path.isfile(manifest_p))

            with open(manifest_p, "r", encoding="utf-8") as fh:
                man = json.load(fh)
            self.assertEqual(man["jobs"][0]["input_rel_path"], "Jobs/Hero_Scene/input/hero_scene.blend")
            self.assertEqual(man["jobs"][0]["input_md5"], md5_file(blend_p))
            self.assertEqual(man["jobs"][0]["local_mirror_dir"], os.path.abspath(local_out_dir))

            # Second stage should skip re-copy cleanly (verify mtime untouched)
            mt_before = os.path.getmtime(staged_blend)
            stage_jobs_for_colab_bridge([job], bridge_dir)
            self.assertEqual(os.path.getmtime(staged_blend), mt_before)

            # Simulate synced Colab frames + audit + video appearing in bridge output folder
            out_rel_dir = os.path.join(bridge_dir, "Jobs", "Hero_Scene", "output")
            os.makedirs(os.path.join(out_rel_dir, "01_FRAMES", "MainCamera"), exist_ok=True)
            os.makedirs(os.path.join(out_rel_dir, "02_VIDEOS"), exist_ok=True)
            with open(os.path.join(out_rel_dir, "00_SCENE_AUDIT.json"), "w", encoding="utf-8") as fh:
                json.dump({"frame_start": 1, "frame_end": 10}, fh)
            prev_png = os.path.join(out_rel_dir, "01_FRAMES", "MainCamera", "0001.png")
            with open(prev_png, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
            mp4_src = os.path.join(out_rel_dir, "02_VIDEOS", "MainCamera_master.mp4")
            with open(mp4_src, "wb") as fh:
                fh.write(b"FTYPMP4_TEST_BYTES" * 16)

            prog = scan_bridge_output_progress(bridge_dir, auto_mirror=True, mirror_frames=False)
            self.assertTrue(prog["has_active_queue"])
            self.assertEqual(prog["total_frames_synced"], 1)
            self.assertEqual(prog["total_frames_expected"], 10)
            self.assertEqual(prog["latest_preview_path"], prev_png)
            self.assertTrue(prog["all_videos_ready"])
            mirrored_mp4 = os.path.join(local_out_dir, "MainCamera_master.mp4")
            self.assertTrue(os.path.isfile(mirrored_mp4))
            self.assertEqual(os.path.getsize(mirrored_mp4), os.path.getsize(mp4_src))

    def test_drive_bridge_api_helpers_and_manifest_resolver(self) -> None:
        # 1) find_drive_bridge_folder prefers writable folder
        svc_find = _FakeDriveService(
            _FakeFilesResource(
                on_list=lambda kw: {
                    "files": [
                        {"id": "readonly_id", "name": BRIDGE_FOLDER_NAME, "capabilities": {"canAddChildren": False}},
                        {"id": "writable_id", "name": BRIDGE_FOLDER_NAME, "capabilities": {"canAddChildren": True}},
                    ]
                }
            )
        )
        self.assertEqual(find_drive_bridge_folder(svc_find, BRIDGE_FOLDER_NAME), "writable_id")

        # 2) resolve_drive_rel_path walks + creates missing folders
        created = []

        def _on_list_walk(kw):
            q = kw.get("q", "")
            if "'bridge_root' in parents" in q and "Jobs" in q:
                return {"files": [{"id": "jobs_dir", "name": "Jobs"}]}
            return {"files": []}

        def _on_create_walk(kw):
            meta = kw["body"]
            created.append(meta)
            return {"id": f"new_{meta['name']}", "name": meta["name"]}

        svc_walk = _FakeDriveService(_FakeFilesResource(on_list=_on_list_walk, on_create=_on_create_walk))
        out_res = resolve_drive_rel_path(svc_walk, "bridge_root", "Jobs/Shot1/output", expect_folder=True, create_missing_folders=True)
        self.assertEqual(out_res["id"], "new_output")
        self.assertEqual([c["name"] for c in created], ["Shot1", "output"])

        # 3) wait_for_drive_synced_file retries until size + md5 match
        attempts = {"n": 0}
        with mock.patch(
            "render_studio.storage.resolve_drive_rel_path",
            side_effect=lambda *args, **kwargs: (
                attempts.__setitem__("n", attempts["n"] + 1)
                or (
                    {"id": "file_pending", "size": "10", "md5Checksum": "wrong"}
                    if attempts["n"] == 1
                    else {"id": "file_ready", "size": "100", "md5Checksum": "abc123"}
                )
            ),
        ):
            meta = wait_for_drive_synced_file(
                svc_find,
                "bridge_root",
                "Jobs/Shot1/input/scene.blend",
                expected_size=100,
                expected_md5="ABC123",
                timeout_sec=5,
                poll_sec=0.01,
            )
        self.assertEqual(meta["id"], "file_ready")
        self.assertEqual(attempts["n"], 2)

        # 4) read_drive_json_file + _resolve_bridge_manifest_jobs
        sample_manifest = {
            "version": 1,
            "jobs": [
                {
                    "tag": "P1",
                    "label": "Shot_One",
                    "input_rel_path": "Jobs/Shot_One/input/a.blend",
                    "input_size_bytes": 55,
                    "input_md5": "deadbeef",
                    "output_rel_path": "Jobs/Shot_One/output",
                    "preset": "ultra_final",
                    "camera_mode": "active_only",
                    "frame_range": "5..15",
                    "resolution_scale": 50,
                    "custom_samples": 64,
                    "scene_name": "Main",
                    "safety_guard": True,
                    "max_crash_retries": 3,
                    "on_job_error": "stop",
                }
            ],
        }
        svc_json = _FakeDriveService(
            _FakeFilesResource(
                on_list=lambda kw: {"files": [{"id": "json_id", "name": ACTIVE_QUEUE_FILENAME}]},
                on_get_media=lambda kw: json.dumps(sample_manifest).encode("utf-8"),
            )
        )
        loaded_man = read_drive_json_file(svc_json, "bridge_root", ACTIVE_QUEUE_FILENAME)
        self.assertIsNotNone(loaded_man)

        jobs = _resolve_bridge_manifest_jobs(
            svc_json,
            "bridge_root",
            loaded_man,
            wait_fn=lambda *a, **kw: {"id": "drive_blend_1"},
            resolve_fn=lambda *a, **kw: {"id": "drive_out_1"},
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].input_spec.kind, "gdrive_file")
        self.assertEqual(jobs[0].input_spec.value, "drive_blend_1")
        self.assertEqual(jobs[0].output_spec.kind, "gdrive_folder")
        self.assertEqual(jobs[0].output_spec.value, "drive_out_1")
        self.assertEqual((jobs[0].frame_start, jobs[0].frame_end), (5, 15))
        self.assertEqual(jobs[0].resolution_scale, 50)
        self.assertEqual(jobs[0].custom_samples, 64)
        self.assertEqual(jobs[0].guard.on_job_error, "stop")

    def test_addon_installer_and_web_ui_v3_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Add-on installer into temp Blender config folder
            cfg_root = os.path.join(tmp, "BlenderConfig")
            os.makedirs(os.path.join(cfg_root, "5.3"), exist_ok=True)
            os.makedirs(os.path.join(cfg_root, "4.5"), exist_ok=True)
            res = install_blender_addon_to_local_blenders(config_root=cfg_root)
            self.assertTrue(res["ok"])
            self.assertEqual(res["versions"], ["5.3", "4.5"])
            self.assertTrue(os.path.isfile(os.path.join(cfg_root, "5.3", "scripts", "addons", "send_to_render_studio.py")))
            self.assertTrue(os.path.isfile(os.path.join(cfg_root, "4.5", "scripts", "addons", "send_to_render_studio.py")))

            # 2) Web UI v3 endpoints + custom native_picker + Bridge stage-and-open
            state_dir = os.path.join(tmp, "ui_state")
            drive_root = os.path.join(tmp, "DriveRoot")
            out_dir = os.path.join(tmp, "LocalOut")
            os.makedirs(drive_root, exist_ok=True)
            blend_p = os.path.join(tmp, "demo_drop.blend")
            with open(blend_p, "wb") as fh:
                fh.write(b"BLENDER-v503_WEB_UI_STAGE")

            srv = create_server(
                port=0,
                state_dir=state_dir,
                desktop_mode=True,
                native_picker=lambda mode: blend_p if mode == "file" else drive_root,
            )
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                # Native picker check
                p_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pick-file", data=b"{}", method="POST")
                with urllib.request.urlopen(p_req, timeout=5) as r:
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["path"], blend_p)

                # Configure Bridge
                cfg_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/bridge/config",
                    data=json.dumps({"bridge_root": drive_root, "auto_mirror_to_local": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(cfg_req, timeout=5) as r:
                    cd = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(cd["bridge_active"])
                    self.assertTrue(cd["bridge_dir"].endswith(BRIDGE_FOLDER_NAME))

                # Stage queue via Bridge without spawning a browser
                st_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/bridge/stage-and-open",
                    data=json.dumps(
                        {
                            "open_browser": False,
                            "jobs": [{"input": blend_p, "output": out_dir, "label": "DropDemo"}],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(st_req, timeout=5) as r:
                    sd = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(sd["ok"])
                    self.assertEqual(sd["staged_count"], 1)
                    self.assertTrue(os.path.isfile(sd["manifest_path"]))

                # GET bridge status reads ACTIVE_QUEUE.json cleanly
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bridge/status", timeout=5) as r:
                    bs = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(bs["progress"]["has_active_queue"])

                # POST /api/install-addon mocked so real %APPDATA% is not touched
                with mock.patch(
                    "render_studio.web_ui.install_blender_addon_to_local_blenders",
                    return_value={"ok": True, "versions": ["5.3"], "message": "Mock installed"},
                ):
                    ad_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/install-addon", data=b"{}", method="POST")
                    with urllib.request.urlopen(ad_req, timeout=5) as r:
                        self.assertTrue(json.loads(r.read().decode("utf-8"))["ok"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_notebook_has_auto_from_desktop_app_and_valid_ast(self) -> None:
        nb_path = os.path.join(REPO_ROOT, "Blender_Render_Studio.ipynb")
        with open(nb_path, "r", encoding="utf-8") as fh:
            nb = json.load(fh)
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        c1_src = "".join(code_cells[0]["source"])
        self.assertIn("AUTO_FROM_DESKTOP_APP = True", c1_src)
        self.assertIn("auto_from_desktop_app=AUTO_FROM_DESKTOP_APP", c1_src)
        for c in code_cells:
            ast.parse("".join(c["source"]))


if __name__ == "__main__":
    unittest.main()

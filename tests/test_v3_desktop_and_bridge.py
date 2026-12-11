import ast
import inspect
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

import render_studio.engine as engine_mod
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
    get_owned_drive_parent_id,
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
    def __init__(self, on_list=None, on_create=None, on_get_media=None, on_get=None):
        self._on_list = on_list
        self._on_create = on_create
        self._on_get_media = on_get_media
        self._on_get = on_get

    def list(self, **kwargs):
        return _FakeReq(self._on_list(kwargs) if self._on_list else {"files": []})

    def create(self, **kwargs):
        return _FakeReq(self._on_create(kwargs) if self._on_create else {"id": "created_id", "name": "dir"})

    def get_media(self, **kwargs):
        return _FakeReq(self._on_get_media(kwargs) if self._on_get_media else b"{}")

    def get(self, **kwargs):
        return _FakeReq(self._on_get(kwargs) if self._on_get else {"id": kwargs.get("fileId", ""), "parents": ["root"], "ownedByMe": True})


class _FakeDriveService:
    def __init__(self, files_res):
        self._files = files_res

    def files(self):
        return self._files


class TestV3DesktopAndBridge(unittest.TestCase):
    def test_bridge_direct_write_single_folder_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            drive_root = os.path.join(tmp, "GDrive_Root")
            target_out_dir = os.path.join(drive_root, "tes")
            local_src_dir = os.path.join(tmp, "local_proj")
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
                output_spec=TargetSpec("local", target_out_dir, target_out_dir),
                preset="opsi_a_studio",
                resolution_scale=75,
                custom_samples=64,
                guard=GuardConfig(enabled=True, max_crash_retries=3, on_job_error="stop"),
            )

            res1 = stage_jobs_for_colab_bridge([job], bridge_dir)
            self.assertTrue(res1["ok"])
            self.assertEqual(res1["staged_count"], 1)
            staged_blend = os.path.join(bridge_dir, "Jobs", "Hero_Scene", "input", "hero_scene.blend")
            staged_fallback_out = os.path.join(bridge_dir, "Jobs", "Hero_Scene", "output")
            self.assertTrue(os.path.isfile(staged_blend))
            # Direct Drive target should NOT pre-create fallback output folder on PC
            self.assertFalse(os.path.exists(staged_fallback_out))

            manifest_p = os.path.join(bridge_dir, ACTIVE_QUEUE_FILENAME)
            with open(manifest_p, "r", encoding="utf-8") as fh:
                man = json.load(fh)
            self.assertEqual(man["jobs"][0]["input_rel_path"], "Jobs/Hero_Scene/input/hero_scene.blend")
            self.assertEqual(man["jobs"][0]["input_md5"], md5_file(blend_p))
            self.assertEqual(man["jobs"][0]["output_drive_rel_path"], "tes")
            self.assertEqual(man["jobs"][0]["output_local_path"], os.path.abspath(target_out_dir))

            # Second stage should skip re-copy cleanly (verify mtime untouched)
            mt_before = os.path.getmtime(staged_blend)
            stage_jobs_for_colab_bridge([job], bridge_dir)
            self.assertEqual(os.path.getmtime(staged_blend), mt_before)
            with open(manifest_p, "r", encoding="utf-8") as fh:
                man = json.load(fh)

            # Same-account Colab resolver routes directly to MyDrive/tes (no fallback)
            resolved_calls = []

            def _fake_resolve(svc, parent_id, rel, expect_folder=True, create_missing_folders=True):
                resolved_calls.append((parent_id, rel))
                return {"id": f"dir_{rel}", "name": rel}

            meta_out = {}
            resolved_jobs = _resolve_bridge_manifest_jobs(
                _FakeDriveService(_FakeFilesResource()),
                "bridge_id",
                man,
                wait_fn=lambda *a, **kw: {"id": "drive_blend_id"},
                resolve_fn=_fake_resolve,
                owned_parent_fn=lambda svc, bid: "my_drive_root",
                meta_out=meta_out,
            )
            self.assertEqual(resolved_calls, [("my_drive_root", "tes")])
            self.assertEqual(resolved_jobs[0].output_spec.value, "dir_tes")
            self.assertFalse(meta_out["P1"]["used_bridge_fallback"])

            # Direct-write outputs appear cleanly in GDrive_Root/tes/{frames,videos}
            os.makedirs(os.path.join(target_out_dir, "frames", "MainCamera"), exist_ok=True)
            os.makedirs(os.path.join(target_out_dir, "videos"), exist_ok=True)
            prev_png = os.path.join(target_out_dir, "frames", "MainCamera", "0001.png")
            with open(prev_png, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
            mp4_path = os.path.join(target_out_dir, "videos", "MainCamera_master.mp4")
            with open(mp4_path, "wb") as fh:
                fh.write(b"FTYPMP4_TEST_BYTES" * 16)

            # Write DONE status.json matching ACTIVE_QUEUE created_at
            status_p = os.path.join(bridge_dir, "Jobs", "Hero_Scene", "status.json")
            with open(status_p, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "manifest_created_at": man["created_at"],
                        "status": "DONE",
                        "frames_expected": 1,
                        "used_bridge_fallback": False,
                        "all_complete": True,
                        "moved_to_target": False,
                        "cleaned_up": False,
                    },
                    fh,
                )

            prog = scan_bridge_output_progress(bridge_dir, auto_mirror=True)
            self.assertTrue(prog["has_active_queue"])
            self.assertEqual(prog["total_frames_synced"], 1)
            self.assertEqual(prog["total_frames_expected"], 1)
            self.assertEqual(prog["latest_preview_path"], prev_png)
            self.assertTrue(prog["all_videos_ready"])
            self.assertFalse(prog["jobs"][0]["in_bridge_temp"])
            self.assertTrue(prog["jobs"][0]["all_complete"])
            self.assertTrue(prog["jobs"][0]["cleaned_up"])
            # Input staged .blend is cleaned up after direct-write finishes
            self.assertFalse(os.path.exists(os.path.join(bridge_dir, "Jobs", "Hero_Scene", "input")))
            # Target folder remains single clean folder with only frames/ and videos/
            self.assertEqual(sorted(os.listdir(target_out_dir)), ["frames", "videos"])

    def test_bridge_fallback_zero_duplication_auto_move_and_legacy_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            drive_root = os.path.join(tmp, "GDrive_Root")
            bridge_dir = ensure_bridge_folder(drive_root)
            local_out_dir = os.path.join(tmp, "PC_Out")
            local_src_dir = os.path.join(tmp, "src")
            os.makedirs(local_src_dir, exist_ok=True)
            blend_p = os.path.join(local_src_dir, "shot2.blend")
            with open(blend_p, "wb") as fh:
                fh.write(b"BLENDER-v503_TEST_PAYLOAD" * 4)

            job = JobSpec(
                tag="P1",
                label="Shot Two",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", local_out_dir, local_out_dir),
                preset="opsi_a_studio",
            )
            stage_jobs_for_colab_bridge([job], bridge_dir)
            with open(os.path.join(bridge_dir, ACTIVE_QUEUE_FILENAME), "r", encoding="utf-8") as fh:
                man = json.load(fh)

            # Different Google account fallback: owned_parent_fn returns None -> routes to Bridge output
            g_out_dir = os.path.join(drive_root, "SharedTarget")
            os.makedirs(g_out_dir, exist_ok=True)
            man_cross = json.loads(json.dumps(man))
            man_cross["jobs"][0]["output_drive_rel_path"] = "SharedTarget"
            resolved_calls = []
            meta_cross = {}
            cross_jobs = _resolve_bridge_manifest_jobs(
                _FakeDriveService(_FakeFilesResource()),
                "bridge_id",
                man_cross,
                wait_fn=lambda *a, **kw: {"id": "b_id"},
                resolve_fn=lambda s, p, r, **kw: (resolved_calls.append((p, r)) or {"id": f"dir_{r}", "name": r}),
                owned_parent_fn=lambda svc, bid: None,
                meta_out=meta_cross,
            )
            self.assertEqual(resolved_calls, [("bridge_id", "Jobs/Shot_Two/output")])
            self.assertEqual(cross_jobs[0].output_spec.value, "dir_Jobs/Shot_Two/output")
            self.assertTrue(meta_cross["P1"]["used_bridge_fallback"])

            # Simulate RUNNING frames inside Bridge temp output -> must NOT move yet
            fallback_out = os.path.join(bridge_dir, "Jobs", "Shot_Two", "output")
            os.makedirs(os.path.join(fallback_out, "frames", "MainCamera"), exist_ok=True)
            os.makedirs(os.path.join(fallback_out, "videos"), exist_ok=True)
            f1 = os.path.join(fallback_out, "frames", "MainCamera", "0001.png")
            with open(f1, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"A" * 64)

            status_p = os.path.join(bridge_dir, "Jobs", "Shot_Two", "status.json")
            with open(status_p, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "manifest_created_at": man["created_at"],
                        "status": "RUNNING",
                        "frames_expected": 1,
                        "used_bridge_fallback": True,
                        "all_complete": False,
                        "moved_to_target": False,
                        "cleaned_up": False,
                    },
                    fh,
                )

            prog_run = scan_bridge_output_progress(bridge_dir, auto_mirror=True)
            self.assertEqual(prog_run["total_frames_synced"], 1)
            self.assertTrue(prog_run["jobs"][0]["in_bridge_temp"])
            self.assertFalse(prog_run["jobs"][0]["moved_to_target"])
            self.assertTrue(os.path.isfile(f1))
            self.assertFalse(os.path.exists(local_out_dir))

            # Now simulate video finished + status DONE
            v1 = os.path.join(fallback_out, "videos", "MainCamera_master.mp4")
            with open(v1, "wb") as fh:
                fh.write(b"FTYPMP4_BYTES" * 16)
            with open(status_p, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "manifest_created_at": man["created_at"],
                        "status": "DONE",
                        "frames_expected": 1,
                        "used_bridge_fallback": True,
                        "all_complete": True,
                        "moved_to_target": False,
                        "cleaned_up": False,
                    },
                    fh,
                )

            prog_done = scan_bridge_output_progress(bridge_dir, auto_mirror=True)
            j_rep = prog_done["jobs"][0]
            self.assertTrue(j_rep["moved_to_target"])
            self.assertFalse(j_rep["in_bridge_temp"])
            self.assertTrue(j_rep["cleaned_up"])
            self.assertEqual(j_rep["output_dir"], os.path.abspath(local_out_dir))
            # Destination has ONLY frames/ and videos/; Bridge output & input are removed (zero duplicates!)
            self.assertEqual(sorted(os.listdir(local_out_dir)), ["frames", "videos"])
            self.assertTrue(os.path.isfile(os.path.join(local_out_dir, "frames", "MainCamera", "0001.png")))
            self.assertTrue(os.path.isfile(os.path.join(local_out_dir, "videos", "MainCamera_master.mp4")))
            self.assertFalse(os.path.exists(fallback_out))
            self.assertFalse(os.path.exists(os.path.join(bridge_dir, "Jobs", "Shot_Two", "input")))

            # Legacy 01_FRAMES / 02_VIDEOS layout compatibility check
            legacy_out = os.path.join(bridge_dir, "Jobs", "LegacyJob", "output")
            os.makedirs(os.path.join(legacy_out, "01_FRAMES", "Cam"), exist_ok=True)
            os.makedirs(os.path.join(legacy_out, "02_VIDEOS"), exist_ok=True)
            with open(os.path.join(legacy_out, "00_SCENE_AUDIT.json"), "w", encoding="utf-8") as fh:
                json.dump({"frame_start": 1, "frame_end": 5}, fh)
            with open(os.path.join(legacy_out, "01_FRAMES", "Cam", "0001.png"), "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"L" * 64)
            with open(os.path.join(legacy_out, "02_VIDEOS", "Cam_master.mp4"), "wb") as fh:
                fh.write(b"MP4" * 16)
            with open(os.path.join(bridge_dir, ACTIVE_QUEUE_FILENAME), "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "version": 1,
                        "created_at": "2026-12-09 20:00:00",
                        "jobs": [{"tag": "P1", "label": "LegacyJob", "output_rel_path": "Jobs/LegacyJob/output"}],
                    },
                    fh,
                )
            prog_leg = scan_bridge_output_progress(bridge_dir, auto_mirror=True)
            self.assertEqual(prog_leg["total_frames_synced"], 1)
            self.assertEqual(prog_leg["total_frames_expected"], 5)
            self.assertTrue(prog_leg["all_videos_ready"])

    def test_drive_bridge_api_helpers_and_manifest_resolver(self) -> None:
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

        # Ownership helper: ownedByMe True vs False
        svc_owned = _FakeDriveService(_FakeFilesResource(on_get=lambda kw: {"id": "b1", "parents": ["my_drive_root"], "ownedByMe": True}))
        self.assertEqual(get_owned_drive_parent_id(svc_owned, "b1"), "my_drive_root")
        svc_shared = _FakeDriveService(_FakeFilesResource(on_get=lambda kw: {"id": "b2", "parents": ["other_root"], "ownedByMe": False}))
        self.assertIsNone(get_owned_drive_parent_id(svc_shared, "b2"))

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

    def test_addon_installer_and_web_ui_english_and_clean_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_root = os.path.join(tmp, "BlenderConfig")
            os.makedirs(os.path.join(cfg_root, "5.3"), exist_ok=True)
            os.makedirs(os.path.join(cfg_root, "4.5"), exist_ok=True)
            res = install_blender_addon_to_local_blenders(config_root=cfg_root)
            self.assertTrue(res["ok"])
            self.assertEqual(res["versions"], ["5.3", "4.5"])
            self.assertTrue(os.path.isfile(os.path.join(cfg_root, "5.3", "scripts", "addons", "send_to_render_studio.py")))
            self.assertTrue(os.path.isfile(os.path.join(cfg_root, "4.5", "scripts", "addons", "send_to_render_studio.py")))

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
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                    html = r.read().decode("utf-8")
                    self.assertIn('<html lang="en"', html)
                    self.assertIn("Start Render", html)
                    self.assertIn("rak-render", html)
                    self.assertIn("no duplicates", html)
                    self.assertIn('id="modalJobData"', html)
                    self.assertNotIn("bridgeMirrorFrames", html)
                    self.assertNotIn("Pengaturan", html)
                    self.assertNotIn("Opsi Lanjutan", html)

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/ui/app.js", timeout=5) as r:
                    js = r.read().decode("utf-8")
                    self.assertIn("openJobOutputFolder", js)
                    self.assertIn("Open Live Output", js)

                p_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pick-file", data=b"{}", method="POST")
                with urllib.request.urlopen(p_req, timeout=5) as r:
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["path"], blend_p)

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

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bridge/status", timeout=5) as r:
                    bs = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(bs["progress"]["has_active_queue"])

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

        # Verify engine.py clean output layout + per-frame progress logging
        eng_src = inspect.getsource(engine_mod)
        self.assertIn("Starting frame", eng_src)
        self.assertNotIn("done_attempt % 5", eng_src)
        for clutter in ("00_SCENE_AUDIT.json", "00_BENCHMARK_PREVIEW", "00_FINAL_SUMMARY.json", "03_LOGS_AND_STATE"):
            self.assertNotIn(clutter, eng_src)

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

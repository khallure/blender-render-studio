import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from render_studio.bridge import ACTIVE_QUEUE_FILENAME, ensure_bridge_folder, stage_jobs_for_colab_bridge
from render_studio.colab_entry import _resolve_bridge_manifest_jobs
from render_studio.config import GuardConfig, JobSpec, TargetSpec, job_from_dict, job_to_dict
from render_studio.engine import compute_dynamic_watchdog_sec, run_job
from render_studio.environment import (
    compare_blend_version,
    find_local_blenders,
    inspect_blend_file,
    select_local_blender,
)
from render_studio.notifier import NotifierConfig, RemoteNotifier
from render_studio.qr_svg import generate_qr_svg
from render_studio.session import SessionStore
from render_studio.web_ui import create_server


class TestV4StudioFeatures(unittest.TestCase):
    def test_compare_blend_version_no_false_newer_warning(self) -> None:
        self.assertEqual(compare_blend_version((5, 3), (5, 3)), 0)
        self.assertEqual(compare_blend_version((5, 2), (5, 3)), -1)
        self.assertEqual(compare_blend_version((5, 4), (5, 3)), 1)
        self.assertEqual(compare_blend_version((4, 5), (5, 0)), -1)

        with mock.patch(
            "render_studio.environment.find_local_blenders",
            return_value=[{"path": r"C:\Blender\blender.exe", "major": 5, "minor": 3, "patch": 0, "version": "5.3.0"}],
        ), mock.patch(
            "render_studio.environment.detect_gpu",
            return_value={"has_gpu": True, "driver_version": 585.0},
        ):
            sel_same = select_local_blender(5, 3)
            self.assertEqual(sel_same["warnings"], [])
            sel_older = select_local_blender(4, 5)
            self.assertFalse(any("newer Blender" in w for w in sel_older["warnings"]))
            sel_newer = select_local_blender(5, 4)
            self.assertTrue(any("newer Blender" in w for w in sel_newer["warnings"]))

    def test_dynamic_watchdog_and_job_spec_serialization(self) -> None:
        self.assertEqual(compute_dynamic_watchdog_sec(300, [40.0], multiplier=3.0), 300)
        self.assertEqual(compute_dynamic_watchdog_sec(300, [40.0, 50.0], multiplier=3.0), 300)
        self.assertEqual(compute_dynamic_watchdog_sec(300, [190.0, 210.0], multiplier=3.0), 600)

        job = JobSpec(
            tag="P1",
            label="FullOverrides",
            input_spec=TargetSpec("local", r"C:\tmp\hero.blend", r"C:\tmp\hero.blend"),
            output_spec=TargetSpec("local", r"C:\tmp\out", r"C:\tmp\out"),
            frame_start=10,
            frame_end=50,
            frame_step=2,
            resolution_x=1280,
            resolution_y=720,
            resolution_scale=75,
            render_engine="CYCLES",
            view_layer="Foreground",
            camera_name="HeroCam",
            blender_bin=r"C:\Blender\5.3\blender.exe",
            python_script=r"C:\scripts\prep.py",
            color_tag="#44A2FF",
        )
        raw = job_to_dict(job)
        restored = job_from_dict(raw, index=1)
        self.assertEqual(restored.frame_step, 2)
        self.assertEqual((restored.resolution_x, restored.resolution_y, restored.resolution_scale), (1280, 720, 75))
        self.assertEqual(restored.render_engine, "CYCLES")
        self.assertEqual(restored.view_layer, "Foreground")
        self.assertEqual(restored.camera_name, "HeroCam")
        self.assertEqual(restored.blender_bin, r"C:\Blender\5.3\blender.exe")
        self.assertEqual(restored.python_script, r"C:\scripts\prep.py")
        self.assertEqual(restored.color_tag, "#44A2FF")

    def test_telegram_pin_pairing_commands_and_hot_reload(self) -> None:
        paired = []
        actions = []
        started = []
        sent_msgs = []
        bot = RemoteNotifier(
            NotifierConfig(telegram_token="tok123", telegram_chat_id=""),
            pairing_pin="654321",
            on_paired=lambda cid: paired.append(cid),
            on_start=lambda: (started.append(True) or "Started"),
            on_action=lambda act: (actions.append(act) or f"Action={act}"),
            post_json_fn=lambda url, pl: sent_msgs.append(pl) or {"ok": True},
        )
        # Wrong PIN refused
        self.assertIn("Invalid pairing PIN", bot.handle_command("/pair 000000", "777") or "")
        self.assertEqual(paired, [])
        # /start before pairing ignored
        self.assertIsNone(bot.handle_command("/start", "777"))

        # Valid 1-time PIN authorizes chat 777 & clears PIN
        res_pair = bot.handle_command("/pair 654321", "777") or ""
        self.assertIn("Paired successfully", res_pair)
        self.assertEqual(paired, ["777"])
        self.assertEqual(bot.handle_command("/start", "777"), "Started")
        self.assertEqual(bot.handle_command("/action shutdown", "777"), "Action=shutdown")
        self.assertEqual(actions, ["shutdown"])
        self.assertIsNone(bot.handle_command("/stop", "888"))

    def test_qr_svg_lan_toggle_readonly_and_settings_hot_reload(self) -> None:
        svg = generate_qr_svg("http://192.168.1.50:8766/?pin=4821")
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn('shape-rendering="crispEdges"', svg)
        self.assertIn("<rect ", svg)

        with tempfile.TemporaryDirectory() as tmp:
            # Mock poll loop so offline test never hits api.telegram.org
            with mock.patch.object(RemoteNotifier, "_poll_loop", return_value=None):
                srv = create_server(port=0, state_dir=tmp, desktop_mode=True)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                lan_url = ""
                try:
                    # 1) Live LAN toggle ON with View-Only mode
                    req_on = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/lan/toggle",
                        data=json.dumps({"enabled": True, "port": 0, "read_only": True}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_on, timeout=5) as r:
                        lan_info = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(lan_info["enabled"])
                    self.assertTrue(lan_info["read_only"])
                    self.assertEqual(len(lan_info["pin"]), 4)
                    lan_url = lan_info["local_url"]

                    # QR SVG endpoint works
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/lan/qr.svg", timeout=5) as r:
                        self.assertEqual(r.headers.get("Content-Type"), "image/svg+xml; charset=utf-8")
                        self.assertIn("<svg ", r.read().decode("utf-8"))

                    # LAN GET /api/status succeeds with PIN, POST /api/stop blocked (403 View-Only)
                    l_port = lan_info["port"]
                    l_pin = lan_info["pin"]
                    req_get = urllib.request.Request(f"http://127.0.0.1:{l_port}/api/status", headers={"X-BRS-Pin": l_pin})
                    with urllib.request.urlopen(req_get, timeout=5) as r:
                        self.assertEqual(json.loads(r.read().decode("utf-8"))["app_name"], "rak-render")

                    req_post_stop = urllib.request.Request(
                        f"http://127.0.0.1:{l_port}/api/stop",
                        data=b"{}",
                        headers={"X-BRS-Pin": l_pin, "Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(req_post_stop, timeout=5)
                    self.assertEqual(ctx.exception.code, 403)
                    ctx.exception.close()

                    # 2) Scheduler arm + cancel
                    req_sched = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/schedule",
                        data=json.dumps(
                            {
                                "mode": "delay",
                                "minutes": 60,
                                "jobs": [{"input": r"C:\a.blend", "output": r"C:\out", "label": "S1"}],
                            }
                        ).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_sched, timeout=5) as r:
                        sd = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(sd["schedule"]["active"])
                    req_del = urllib.request.Request(f"http://127.0.0.1:{port}/api/schedule", method="DELETE")
                    with urllib.request.urlopen(req_del, timeout=5) as r:
                        self.assertFalse(json.loads(r.read().decode("utf-8"))["schedule"]["active"])

                    # 3) Backup export -> import hot-reloads Telegram config immediately
                    req_exp = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/settings/export", timeout=5)
                    backup = json.loads(req_exp.read().decode("utf-8"))
                    self.assertEqual(backup["schema"], "rak-render-backup-v1")
                    backup["notifier"] = {"telegram_token": "tok_imported", "telegram_chat_id": "9988", "discord_webhook": ""}
                    backup["desktop_settings"]["theme"] = "light"

                    req_imp = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/settings/import",
                        data=json.dumps(backup).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req_imp, timeout=5) as r:
                        imp_res = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(imp_res["notifier"]["telegram_token"], "tok_imported")
                    self.assertEqual(imp_res["desktop_settings"]["theme"], "light")
                finally:
                    # Cleanly shut down LAN server & host server
                    try:
                        req_off = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/lan/toggle",
                            data=json.dumps({"enabled": False}).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        urllib.request.urlopen(req_off, timeout=3).close()
                    except Exception:
                        pass
                    srv.shutdown()
                    srv.server_close()

    def test_colab_bridge_propagates_job_data_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            drive_root = os.path.join(tmp, "GDrive")
            target_out = os.path.join(drive_root, "CleanOut")
            os.makedirs(drive_root, exist_ok=True)
            blend_p = os.path.join(tmp, "scene.blend")
            with open(blend_p, "wb") as fh:
                fh.write(b"BLENDER-v503" * 4)

            bridge_dir = ensure_bridge_folder(drive_root)
            job = JobSpec(
                tag="P1",
                label="V4Overrides",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", target_out, target_out),
                frame_start=1,
                frame_end=9,
                frame_step=4,
                resolution_x=960,
                resolution_y=540,
                resolution_scale=80,
                render_engine="CYCLES",
                view_layer="HeroLayer",
                camera_name="CamMain",
            )
            stage_jobs_for_colab_bridge([job], bridge_dir)
            with open(os.path.join(bridge_dir, ACTIVE_QUEUE_FILENAME), "r", encoding="utf-8") as fh:
                man = json.load(fh)
            resolved = _resolve_bridge_manifest_jobs(
                svc=object(),
                bridge_id="b_id",
                manifest=man,
                wait_fn=lambda *a, **kw: {"id": "blend_drv"},
                resolve_fn=lambda *a, **kw: {"id": "out_drv"},
                owned_parent_fn=lambda s, bid: "my_drive",
            )
            rj = resolved[0]
            self.assertEqual(rj.frame_step, 4)
            self.assertEqual((rj.resolution_x, rj.resolution_y, rj.resolution_scale), (960, 540, 80))
            self.assertEqual(rj.render_engine, "CYCLES")
            self.assertEqual(rj.view_layer, "HeroLayer")
            self.assertEqual(rj.camera_name, "CamMain")

    def test_real_blender_inspect_use_file_output_and_pre_script(self) -> None:
        blenders = find_local_blenders()
        if not blenders:
            self.skipTest("No local Blender installed.")
        bbin = blenders[0]["path"]

        with tempfile.TemporaryDirectory() as tmp:
            blend_p = os.path.join(tmp, "use_file_output_guard.blend")
            out_p = os.path.join(tmp, "out")
            marker_p = os.path.join(tmp, "prescript_ran.txt")
            pre_py = os.path.join(tmp, "pre.py")
            with open(pre_py, "w", encoding="utf-8") as fh:
                fh.write(
                    "import os, bpy\n"
                    f"with open(r'{marker_p}', 'w', encoding='utf-8') as f:\n"
                    "    f.write(bpy.context.scene.name + '|' + os.environ.get('RAK_RENDER_JOB_LABEL', ''))\n"
                )

            make_py = os.path.join(tmp, "mk.py")
            with open(make_py, "w", encoding="utf-8") as fh:
                fh.write(
                    f"""import math, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = 'CYCLES'
s.render.resolution_x = 320
s.render.resolution_y = 240
s.frame_start = 1
s.frame_end = 1
s.cycles.samples = 8
if hasattr(s.render, "use_file_output"):
    s.render.use_file_output = False
bpy.ops.mesh.primitive_cube_add(size=1.5)
bpy.ops.object.light_add(type='AREA', location=(2,-2,3))
bpy.ops.object.camera_add(location=(0,-4.5,1), rotation=(math.radians(78),0,0))
s.camera = bpy.context.active_object
bpy.ops.wm.save_as_mainfile(filepath=r'{blend_p.replace("\\", "\\\\")}')
"""
                )
            subprocess.run([bbin, "-b", "--python-exit-code", "1", "--python", make_py], check=True, capture_output=True)

            # Inspect: checks scenes_detail, cache hit, and Blender 5.2+ use_file_output disabled warning
            ins1 = inspect_blend_file(blend_p, blender_bin=bbin)
            self.assertEqual(ins1["inspected_via"], "blender")
            self.assertIn("Scene", ins1["scenes_detail"])
            if hasattr(ins1, "get") and not ins1["use_file_output"]:
                self.assertTrue(ins1["file_output_disabled"])
                self.assertTrue(any("5.2+" in w for w in ins1["warnings"]))

            with mock.patch("render_studio.environment.subprocess.run", side_effect=AssertionError("Should hit cache")):
                ins2 = inspect_blend_file(blend_p, blender_bin=bbin)
            self.assertEqual(ins2["frame_end"], 1)

            # Render still succeeds cleanly because render_worker re-enables use_file_output & runs pre-script
            job = JobSpec(
                tag="P1",
                label="Bug1AndPreScript",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", out_p, out_p),
                preset="draft_fast",
                guard=GuardConfig(enabled=False),
                allow_cpu=True,
                blender_bin=bbin,
                python_script=pre_py,
            )
            res = run_job(job, backend="local")
            self.assertTrue(res["all_complete"])
            self.assertTrue(os.path.isfile(marker_p))
            with open(marker_p, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read().strip(), "Scene|Bug1AndPreScript")
            self.assertEqual(sorted(os.listdir(out_p)), ["frames", "videos"])


if __name__ == "__main__":
    unittest.main()

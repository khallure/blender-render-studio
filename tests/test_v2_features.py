import ast
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from render_studio.config import GuardConfig, JobSpec, TargetSpec
from render_studio.engine import run_job, run_queue
from render_studio.environment import find_local_blenders
from render_studio.notifier import NotifierConfig, RemoteNotifier, build_multipart_form
from render_studio.session import SessionStore


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestV2Features(unittest.TestCase):
    def test_session_store_and_history_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = SessionStore(state_dir=tmp)
            job = JobSpec(
                tag="P1",
                label="SessJob",
                input_spec=TargetSpec("local", r"C:\demo\a.blend", r"C:\demo\a.blend"),
                output_spec=TargetSpec("local", r"C:\demo\out", r"C:\demo\out"),
                resolution_scale=50,
            )
            st.save_session([job], status="PAUSED", current_index=0)
            loaded = st.load_session()
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["status"], "PAUSED")
            jobs = st.load_session_jobs()
            self.assertEqual(jobs[0].resolution_scale, 50)
            st.clear_session()
            self.assertIsNone(st.load_session())

            for i in range(60):
                st.append_history({"label": f"Job_{i}"}, max_entries=50)
            hist = st.load_history()
            self.assertEqual(len(hist), 50)
            self.assertEqual(hist[0]["label"], "Job_59")

            st.save_notifier_config({"telegram_token": "tok", "telegram_chat_id": "123", "discord_webhook": "https://d"})
            nc = st.load_notifier_config()
            self.assertEqual(nc["telegram_token"], "tok")
            self.assertEqual(nc["telegram_chat_id"], "123")

    def test_notifier_multipart_and_interactive_bot_security(self) -> None:
        posts = []
        raw_posts = []
        flags = {"paused": False, "stopped": False}

        with tempfile.TemporaryDirectory() as tmp:
            img_p = os.path.join(tmp, "frame.png")
            with open(img_p, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n" + b"X" * 64)

            body, ctype = build_multipart_form({"chat_id": "111"}, "photo", "frame.png", b"ABC")
            self.assertIn("multipart/form-data; boundary=", ctype)
            self.assertIn(b'filename="frame.png"', body)

            rn = RemoteNotifier(
                NotifierConfig(telegram_token="bot123", telegram_chat_id="111", discord_webhook="https://discord.test/hook"),
                status_provider=lambda: "STATUS_OK",
                preview_provider=lambda: img_p,
                on_pause=lambda: flags.__setitem__("paused", True),
                on_resume=lambda: flags.__setitem__("paused", False),
                on_stop=lambda: flags.__setitem__("stopped", True),
                post_json_fn=lambda url, payload: posts.append((url, payload)) or {"ok": True},
                post_raw_fn=lambda url, b, ct: raw_posts.append((url, ct)) or {"ok": True},
            )
            rn.send_message("Halo")
            self.assertEqual(len(posts), 2)
            self.assertTrue(rn.send_photo(img_p, caption="Bench"))
            self.assertEqual(len(raw_posts), 2)

            # Unauthorized chat_id MUST be ignored
            self.assertIsNone(rn.handle_command("/stop", "999"))
            self.assertFalse(flags["stopped"])

            self.assertEqual(rn.handle_command("/status", "111"), "STATUS_OK")
            self.assertIn("Latest preview sent", rn.handle_command("/preview", "111") or "")
            self.assertEqual(len(raw_posts), 4)
            rn.handle_command("/pause", "111")
            self.assertTrue(flags["paused"])
            rn.handle_command("/resume", "111")
            self.assertFalse(flags["paused"])
            rn.handle_command("/stop", "111")
            self.assertTrue(flags["stopped"])

    def test_auto_retry_recovery_and_skip_policy(self) -> None:
        blenders = find_local_blenders()
        if not blenders:
            self.skipTest("Blender lokal tidak ditemukan di mesin ini.")
        bbin = blenders[0]["path"]

        with tempfile.TemporaryDirectory() as tmp:
            bad_blend = os.path.join(tmp, "bad_missing.blend")
            good_blend = os.path.join(tmp, "good_scene.blend")
            bad_out = os.path.join(tmp, "out_bad")
            good_out = os.path.join(tmp, "out_good")

            prep_py = os.path.join(tmp, "prep.py")
            with open(prep_py, "w", encoding="utf-8") as fh:
                fh.write(
                    f"""import math, bpy
# 1) Good minimal scene (no guard, 1 frame)
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = 'CYCLES'
s.render.resolution_x = 640
s.render.resolution_y = 360
s.render.resolution_percentage = 100
s.frame_start = 1
s.frame_end = 1
s.cycles.samples = 8
w = bpy.data.worlds.new("W")
s.world = w
w.use_nodes = True
wn, wl = w.node_tree.nodes, w.node_tree.links
wn.clear()
wo = wn.new("ShaderNodeOutputWorld")
wb = wn.new("ShaderNodeBackground")
wb.inputs["Strength"].default_value = 2.0
wt = wn.new("ShaderNodeTexNoise")
wt.inputs["Scale"].default_value = 22.0
wl.new(wt.outputs["Color"], wb.inputs["Color"])
wl.new(wb.outputs["Background"], wo.inputs["Surface"])
bpy.ops.mesh.primitive_cube_add(size=1.5)
bpy.ops.object.light_add(type='AREA', location=(2,-2,3))
bpy.ops.object.camera_add(location=(0,-4.5,1), rotation=(math.radians(78),0,0))
s.camera = bpy.context.active_object
bpy.ops.wm.save_as_mainfile(filepath=r'{good_blend.replace("\\", "\\\\")}')

# 2) Bad scene with missing image
img = bpy.data.images.new('LostImg', width=64, height=64)
img.use_fake_user = True
img.source = 'FILE'
img.filepath = r'{os.path.join(tmp, "missing_x.png").replace("\\", "\\\\")}'
bpy.ops.wm.save_as_mainfile(filepath=r'{bad_blend.replace("\\", "\\\\")}')
"""
                )
            subprocess.run([bbin, "-b", "--python-exit-code", "1", "--python", prep_py], check=True, capture_output=True)

            # A) Skip policy test in run_queue: bad job skips -> good job still runs!
            j_bad = JobSpec(
                tag="P1",
                label="BadJob",
                input_spec=TargetSpec("local", bad_blend, bad_blend),
                output_spec=TargetSpec("local", bad_out, bad_out),
                preset="draft_fast",
                guard=GuardConfig(enabled=True, on_job_error="skip"),
                allow_cpu=True,
            )
            j_good = JobSpec(
                tag="P2",
                label="GoodJob",
                input_spec=TargetSpec("local", good_blend, good_blend),
                output_spec=TargetSpec("local", good_out, good_out),
                preset="draft_fast",
                guard=GuardConfig(enabled=False, max_crash_retries=1),
                allow_cpu=True,
            )
            res = run_queue([j_bad, j_good], backend="local", blender_bin=bbin)
            self.assertEqual(len(res), 2)
            self.assertEqual(res[0]["status"], "GUARD_STOPPED")
            self.assertTrue(res[1].get("all_complete"))

            # B) Auto-retry test: fail first Popen call cleanly, succeed on retry
            retry_out = os.path.join(tmp, "out_retry")
            j_retry = JobSpec(
                tag="P1",
                label="RetryJob",
                input_spec=TargetSpec("local", good_blend, good_blend),
                output_spec=TargetSpec("local", retry_out, retry_out),
                preset="draft_fast",
                guard=GuardConfig(enabled=False, max_crash_retries=1),
                allow_cpu=True,
            )
            events = []
            real_popen = subprocess.Popen
            calls = {"worker": 0}

            class _FakeStdout:
                def __init__(self, lines):
                    self._it = iter(lines)

                def __iter__(self):
                    return self._it

                def close(self):
                    return

            class _FakeCrashProc:
                def __init__(self) -> None:
                    self.stdout = _FakeStdout(["RAYTRACED_DEVICE=CPU\n", "FRAME_START|1|0001.png\n"])

                def poll(self):
                    return 1

                def wait(self):
                    return 1

                def terminate(self):
                    return

                def kill(self):
                    return

            def _popen_side_effect(cmd, *args, **kwargs):
                if isinstance(cmd, (list, tuple)) and any("render_worker.py" in str(part) for part in cmd):
                    calls["worker"] += 1
                    if calls["worker"] == 1:
                        return _FakeCrashProc()
                return real_popen(cmd, *args, **kwargs)

            with mock.patch("render_studio.engine.subprocess.Popen", side_effect=_popen_side_effect):
                r_ret = run_job(j_retry, backend="local", blender_bin=bbin, event_cb=lambda ev: events.append(ev))
            self.assertTrue(r_ret["all_complete"])
            self.assertEqual(calls["worker"], 2)
            self.assertTrue(any(e.get("type") == "retry" for e in events))

    def test_real_blender_scene_override_scale_pause_and_addon(self) -> None:
        blenders = find_local_blenders()
        if not blenders:
            self.skipTest("Blender lokal tidak ditemukan di mesin ini.")
        bbin = blenders[0]["path"]

        # 1) Validate Blender Addon AST + real Blender 5.3 register/unregister
        addon_p = os.path.join(REPO_ROOT, "blender_addon", "send_to_render_studio.py")
        with open(addon_p, "r", encoding="utf-8") as fh:
            ast.parse(fh.read())
        test_addon_expr = (
            "import importlib.util\n"
            f"spec = importlib.util.spec_from_file_location('brs_addon', r'{addon_p}')\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "mod.register()\n"
            "assert hasattr(mod.bpy.types.Scene, 'brs_bridge')\n"
            "mod.unregister()\n"
            "print('ADDON_BLENDER_REGISTER_OK')\n"
        )
        ares = subprocess.run(
            [bbin, "-b", "--python-exit-code", "1", "--python-expr", test_addon_expr],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("ADDON_BLENDER_REGISTER_OK", ares.stdout)

        # 2) Multi-scene .blend override (AltScene, resolution_scale=50 -> 320x180) + Pause/Resume flag test
        with tempfile.TemporaryDirectory() as tmp:
            blend_p = os.path.join(tmp, "multiscene.blend")
            out_p = os.path.join(tmp, "out_override")
            make_py = os.path.join(tmp, "make_multi.py")
            with open(make_py, "w", encoding="utf-8") as fh:
                fh.write(
                    f"""import math, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
alt = bpy.data.scenes.new("AltScene")
alt.render.engine = 'CYCLES'
alt.render.resolution_x = 640
alt.render.resolution_y = 360
alt.render.resolution_percentage = 100
alt.frame_start = 1
alt.frame_end = 2
alt.cycles.samples = 16
w = bpy.data.worlds.new("W2")
alt.world = w
w.use_nodes = True
wn, wl = w.node_tree.nodes, w.node_tree.links
wn.clear()
wo = wn.new("ShaderNodeOutputWorld")
wb = wn.new("ShaderNodeBackground")
wb.inputs["Strength"].default_value = 2.0
wt = wn.new("ShaderNodeTexNoise")
wt.inputs["Scale"].default_value = 20.0
wl.new(wt.outputs["Color"], wb.inputs["Color"])
wl.new(wb.outputs["Background"], wo.inputs["Surface"])

bpy.context.window.scene = alt
bpy.ops.mesh.primitive_cube_add(size=1.6)
bpy.ops.object.light_add(type='AREA', location=(2,-2,3))
bpy.ops.object.camera_add(location=(0,-4.5,1), rotation=(math.radians(78),0,0))
alt.camera = bpy.context.active_object
bpy.context.window.scene = bpy.data.scenes[0]
bpy.ops.wm.save_as_mainfile(filepath=r'{blend_p.replace("\\", "\\\\")}')
"""
                )
            subprocess.run([bbin, "-b", "--python-exit-code", "1", "--python", make_py], check=True, capture_output=True)

            pause_ev = threading.Event()
            pause_ev.set()  # Pause right before Frame 1 until observer resumes after seeing PAUSED_WAITING!
            events = []
            preview_copy = os.path.join(tmp, "live_prev.png")

            def _on_ev(ev):
                events.append(ev)
                if ev.get("type") == "pause":
                    threading.Timer(0.8, pause_ev.clear).start()

            # Failsafe timer well beyond audit + Blender startup (~4-6s)
            failsafe = threading.Timer(25.0, pause_ev.clear)
            failsafe.daemon = True
            failsafe.start()

            job = JobSpec(
                tag="P1",
                label="AltOverride",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", out_p, out_p),
                preset="opsi_a_studio",
                guard=GuardConfig(enabled=False),
                allow_cpu=True,
                resolution_scale=50,
                custom_samples=8,
                scene_name="AltScene",
            )
            res = run_job(job, backend="local", blender_bin=bbin, pause_event=pause_ev, event_cb=_on_ev, preview_out_path=preview_copy)
            failsafe.cancel()
            self.assertTrue(res["all_complete"])
            self.assertTrue(any(e.get("type") == "pause" for e in events))
            self.assertTrue(any(e.get("type") == "resume" for e in events))
            self.assertTrue(os.path.isfile(preview_copy))

            # Check actual PNG resolution from IHDR bytes: 50% of 640x360 = 320x180
            f1 = os.path.join(out_p, "frames", "Camera", "0001.png")
            with open(f1, "rb") as fh:
                hdr = fh.read(24)
            w, h = struct.unpack(">II", hdr[16:24])
            self.assertEqual((w, h), (320, 180))


if __name__ == "__main__":
    unittest.main()

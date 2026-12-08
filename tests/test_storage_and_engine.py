import json
import os
import subprocess
import sys
import tempfile
import unittest

from render_studio.config import GuardConfig, JobSpec, TargetSpec
from render_studio.engine import GuardAbort, run_job
from render_studio.environment import find_ffmpeg, find_ffprobe, find_local_blenders
from render_studio.storage import LocalStorage


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestStorageAndEngine(unittest.TestCase):
    def test_local_storage_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            st = LocalStorage(out_dir)
            f_ref = st.ensure_folder(st.root_ref, "01_FRAMES")
            st.upsert_bytes(st.root_ref, "hello.json", b'{"ok":true}', "application/json")

            src = os.path.join(tmp, "sample.bin")
            with open(src, "wb") as fh:
                fh.write(b"X" * 2048)
            st.upload_file(f_ref, "0001.bin", src)
            listed = st.list_files(f_ref)
            self.assertIn("0001.bin", listed)
            self.assertEqual(listed["0001.bin"]["size"], 2048)

    def test_guard_stops_on_missing_images(self) -> None:
        blenders = find_local_blenders()
        if not blenders:
            self.skipTest("Blender lokal tidak ditemukan di mesin ini.")
        bbin = blenders[0]["path"]

        with tempfile.TemporaryDirectory() as tmp:
            blend_p = os.path.join(tmp, "missing_img.blend")
            out_p = os.path.join(tmp, "out")
            make_py = (
                "import bpy\n"
                "s = bpy.context.scene\n"
                "s.render.engine = 'CYCLES'\n"
                "s.frame_start = 1\n"
                "s.frame_end = 1\n"
                "s.render.resolution_x = 320\n"
                "s.render.resolution_y = 180\n"
                "img = bpy.data.images.new('MissingTex', width=64, height=64)\n"
                "img.use_fake_user = True\n"
                "img.source = 'FILE'\n"
                "img.filepath = r'" + os.path.join(tmp, "does_not_exist.png").replace("\\", "\\\\") + "'\n"
                "bpy.ops.wm.save_as_mainfile(filepath=r'" + blend_p.replace("\\", "\\\\") + "')\n"
            )
            subprocess.run(
                [bbin, "-b", "--python-exit-code", "1", "--python-expr", make_py],
                check=True,
                capture_output=True,
                text=True,
            )

            job = JobSpec(
                tag="P1",
                label="MissingTexTest",
                input_spec=TargetSpec("local", blend_p, blend_p),
                output_spec=TargetSpec("local", out_p, out_p),
                preset="draft_fast",
                guard=GuardConfig(enabled=True),
                allow_cpu=True,
            )
            with self.assertRaises(GuardAbort) as ctx:
                run_job(job, backend="local", blender_bin=bbin)
            self.assertEqual(ctx.exception.reason, "MISSING_PACKED_IMAGES")
            report_p = os.path.join(out_p, "00_STOP_REPORT.json")
            self.assertTrue(os.path.isfile(report_p))
            with open(report_p, "r", encoding="utf-8") as fh:
                rep = json.load(fh)
            self.assertEqual(rep["stopped_at_frame"], "PRE_RENDER_AUDIT")

    def test_real_blender_e2e_and_auto_resume(self) -> None:
        blenders = find_local_blenders()
        if not blenders:
            self.skipTest("Blender lokal tidak ditemukan di mesin ini.")
        bbin = blenders[0]["path"]
        ffmpeg_bin = find_ffmpeg()
        ffprobe_bin = find_ffprobe()

        with tempfile.TemporaryDirectory() as tmp:
            blend_p = os.path.join(tmp, "e2e_test_scene.blend")
            out_p = os.path.join(tmp, "e2e_output")
            scene_py = os.path.join(tmp, "make_scene.py")
            with open(scene_py, "w", encoding="utf-8") as fh:
                fh.write(
                    """import math
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = 'CYCLES'
s.render.resolution_x = 640
s.render.resolution_y = 360
s.render.resolution_percentage = 100
s.render.fps = 24
s.frame_start = 1
s.frame_end = 3
s.cycles.samples = 16
try:
    s.view_settings.view_transform = 'AgX'
except Exception:
    pass

# Rich procedural Noise world + lit cube so PNG compresses > 20 KB (passes 10 KB guard)
w = bpy.data.worlds.new("StudioWorld")
s.world = w
w.use_nodes = True
wn = w.node_tree.nodes
wl = w.node_tree.links
wn.clear()
wo = wn.new("ShaderNodeOutputWorld")
wb = wn.new("ShaderNodeBackground")
wb.inputs["Strength"].default_value = 2.0
wt = wn.new("ShaderNodeTexNoise")
wt.inputs["Scale"].default_value = 25.0
wt.inputs["Detail"].default_value = 8.0
wl.new(wt.outputs["Color"], wb.inputs["Color"])
wl.new(wb.outputs["Background"], wo.inputs["Surface"])

bpy.ops.mesh.primitive_cube_add(size=1.8, location=(0, 0, 0))
cube = bpy.context.active_object
mat = bpy.data.materials.new("TexMat")
mat.use_nodes = True
mn = mat.node_tree.nodes
ml = mat.node_tree.links
bsdf = mn.get("Principled BSDF")
nt = mn.new("ShaderNodeTexNoise")
nt.inputs["Scale"].default_value = 18.0
nt.inputs["Detail"].default_value = 6.0
ml.new(nt.outputs["Color"], bsdf.inputs["Base Color"])
cube.data.materials.append(mat)
for f in (1, 2, 3):
    cube.rotation_euler = (0.3 * f, 0.5 * f, 0.2 * f)
    cube.keyframe_insert(data_path="rotation_euler", frame=f)

bpy.ops.object.light_add(type='AREA', location=(3, -3, 4))
light = bpy.context.active_object
light.data.energy = 300

bpy.ops.object.camera_add(location=(0, -5.2, 1.5), rotation=(math.radians(75), 0, 0))
s.camera = bpy.context.active_object

# Enable Compositor node tree cleanly (Blender 4/5 compatible)
s.render.use_compositing = True
tree = getattr(s, "node_tree", None)
if tree is None and hasattr(s, "compositing_node_group"):
    ng = bpy.data.node_groups.new("CompTree", "CompositorNodeTree")
    s.compositing_node_group = ng
    tree = ng
if tree is not None:
    cn = tree.nodes
    cl = tree.links
    cn.clear()
    rl = cn.new("CompositorNodeRLayers")
    out_node = cn.new("CompositorNodeComposite") if "CompositorNodeComposite" in dir(bpy.types) else cn.new("NodeGroupOutput")
    if hasattr(tree, "interface") and out_node.bl_idname == "NodeGroupOutput":
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    cl.new(rl.outputs["Image"], out_node.inputs[0])

bpy.ops.wm.save_as_mainfile(filepath=r'"""
                    + blend_p.replace("\\", "\\\\")
                    + """')
"""
                )

            subprocess.run([bbin, "-b", "--python", scene_py], check=True, capture_output=True, text=True)

            # 1) Full CLI E2E run
            cmd = [
                sys.executable,
                "-m",
                "render_studio.cli",
                "render",
                "--input",
                blend_p,
                "--output",
                out_p,
                "--backend",
                "local",
                "--preset",
                "draft_fast",
                "--allow-cpu",
                "--blender",
                bbin,
            ]
            res1 = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
            self.assertEqual(res1.returncode, 0, msg=res1.stdout + "\n" + res1.stderr)
            self.assertIn("P1_ALL_DONE_VERIFIED=TRUE", res1.stdout)

            self.assertTrue(os.path.isfile(os.path.join(out_p, "00_SCENE_AUDIT.json")))
            self.assertTrue(os.path.isfile(os.path.join(out_p, "00_BENCHMARK_PREVIEW.png")))
            self.assertTrue(os.path.isfile(os.path.join(out_p, "00_FINAL_SUMMARY.json")))

            frames_dir = os.path.join(out_p, "01_FRAMES", "Camera")
            for f in ("0001.png", "0002.png", "0003.png"):
                fp = os.path.join(frames_dir, f)
                self.assertTrue(os.path.isfile(fp), msg=f"Missing {fp}")
                self.assertGreater(os.path.getsize(fp), 10240)

            if ffmpeg_bin:
                mp4_p = os.path.join(out_p, "02_VIDEOS", "Camera_master.mp4")
                self.assertTrue(os.path.isfile(mp4_p))
                self.assertGreater(os.path.getsize(mp4_p), 1024)
                if ffprobe_bin:
                    probe = subprocess.run(
                        [ffprobe_bin, "-v", "error", "-show_streams", "-of", "json", mp4_p],
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    pdata = json.loads(probe.stdout)
                    vstream = [st for st in pdata["streams"] if st.get("codec_type") == "video"][0]
                    self.assertEqual(vstream.get("color_primaries"), "bt709")

            # 2) Auto-resume test: delete 0002.png and re-run exact same command
            os.remove(os.path.join(frames_dir, "0002.png"))
            res2 = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
            self.assertEqual(res2.returncode, 0, msg=res2.stdout + "\n" + res2.stderr)
            self.assertIn("Existing=2/3 | ToRender=1", res2.stdout)
            self.assertIn("P1_ALL_DONE_VERIFIED=TRUE", res2.stdout)
            self.assertTrue(os.path.isfile(os.path.join(frames_dir, "0002.png")))


if __name__ == "__main__":
    unittest.main()

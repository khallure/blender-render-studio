import argparse
import json
import os
import re
import sys
import time
import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--mode", choices=["bench", "frames"], required=True)
ap.add_argument("--preset-json", required=True)
ap.add_argument("--camera", default="")
ap.add_argument("--frames-json", default="[]")
ap.add_argument("--out-dir", required=True)
ap.add_argument("--comp-extra-dir", required=True)
ap.add_argument("--unit-name", default="Main")
ap.add_argument("--allow-cpu", action="store_true")
ap.add_argument("--bench-frame", type=int, default=-999999)
ap.add_argument("--scene-name", default="")
ap.add_argument("--resolution-scale", type=int, default=0)
ap.add_argument("--custom-samples", type=int, default=0)
ap.add_argument("--pause-flag", default="")
args = ap.parse_args(argv)

preset = json.loads(args.preset_json)
if args.scene_name:
    if args.scene_name not in bpy.data.scenes:
        raise RuntimeError(
            f"Scene '{args.scene_name}' tidak ditemukan. Pilihan: {[sc.name for sc in bpy.data.scenes]}"
        )
    s = bpy.data.scenes[args.scene_name]
    if getattr(bpy.context, "window", None) is not None:
        bpy.context.window.scene = s
else:
    s = bpy.context.scene

if not preset.get("preserve_scene_settings", False) or s.render.engine == "CYCLES":
    if s.render.engine != "CYCLES":
        s.render.engine = "CYCLES"

chosen_backend = "CPU"
if s.render.engine == "CYCLES":
    prefs = bpy.context.preferences.addons["cycles"].preferences
    gpu_found = None
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            matches = [d for d in prefs.devices if d.type == backend]
            if matches:
                for d in prefs.devices:
                    d.use = d.type == backend
                s.cycles.device = "GPU"
                gpu_found = backend
                break
        except Exception:
            pass
    if gpu_found:
        chosen_backend = gpu_found
    elif args.allow_cpu:
        s.cycles.device = "CPU"
        chosen_backend = "CPU"
    else:
        raise RuntimeError(
            "CYCLES GPU (OPTIX/CUDA/HIP/ONEAPI/METAL) TIDAK TERDETEKSI! "
            "Jika ingin paksa render CPU di PC ini, jalankan dengan opsi allow_cpu (--allow-cpu)."
        )

    if not preset.get("preserve_scene_settings", False):
        s.cycles.samples = int(preset["samples"])
        s.cycles.use_adaptive_sampling = bool(preset["use_adaptive_sampling"])
        s.cycles.adaptive_threshold = float(preset["adaptive_threshold"])
        s.cycles.max_bounces = int(preset["max_bounces"])
        s.cycles.diffuse_bounces = int(preset["diffuse_bounces"])
        s.cycles.glossy_bounces = int(preset["glossy_bounces"])
        s.cycles.transmission_bounces = int(preset["transmission_bounces"])
        s.cycles.transparent_max_bounces = int(preset["transparent_max_bounces"])
        s.cycles.volume_bounces = int(preset["volume_bounces"])
        s.cycles.caustics_reflective = bool(preset["caustics_reflective"])
        s.cycles.caustics_refractive = bool(preset["caustics_refractive"])

    s.cycles.use_denoising = True
    s.cycles.denoiser = "OPENIMAGEDENOISE"
    if hasattr(s.cycles, "denoising_input_passes"):
        s.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    if hasattr(s.cycles, "denoising_use_gpu"):
        s.cycles.denoising_use_gpu = False
    if int(args.custom_samples) > 0:
        s.cycles.samples = int(args.custom_samples)

if int(args.resolution_scale) > 0:
    s.render.resolution_percentage = int(args.resolution_scale)

if hasattr(s.render, "compositor_device"):
    s.render.compositor_device = "CPU"
s.render.use_persistent_data = True
s.render.use_compositing = True
if hasattr(s, "use_nodes") and (getattr(s, "node_tree", None) is not None):
    s.use_nodes = True

orig_fmt = s.render.image_settings.file_format
preserve_exr = bool(preset.get("preserve_exr", True))
allowed_formats = ("PNG", "OPEN_EXR", "OPEN_EXR_MULTILAYER") if preserve_exr else ("PNG",)
if orig_fmt not in allowed_formats:
    s.render.image_settings.file_format = "PNG"
    if orig_fmt in ("FFMPEG", "AVI_JPEG", "AVI_RAW"):
        s.render.image_settings.color_mode = "RGBA"
if s.render.image_settings.file_format == "PNG" and preset.get("color_depth"):
    s.render.image_settings.color_depth = str(preset["color_depth"])

visited = set()


def remap_output_nodes(tree):
    if tree is None or id(tree) in visited:
        return
    visited.add(id(tree))
    for n in tree.nodes:
        if n.bl_idname == "CompositorNodeOutputFile" or getattr(n, "type", "") == "OUTPUT_FILE":
            safe_node = re.sub(r"[^A-Za-z0-9._-]+", "_", n.name)
            sub_dir = os.path.join(args.comp_extra_dir, args.unit_name, safe_node)
            os.makedirs(sub_dir, exist_ok=True)
            n.base_path = sub_dir + "/"
        sub = getattr(n, "node_tree", None)
        if sub is not None:
            remap_output_nodes(sub)


remap_output_nodes(getattr(s, "node_tree", None))
remap_output_nodes(getattr(s, "compositing_node_group", None))

if args.camera:
    cam_obj = s.objects.get(args.camera) or bpy.data.objects.get(args.camera)
    if cam_obj is None:
        raise RuntimeError(f"Camera '{args.camera}' tidak ditemukan.")
    s.camera = cam_obj

os.makedirs(args.out_dir, exist_ok=True)
samples_info = getattr(s.cycles, "samples", 0) if s.render.engine == "CYCLES" else 0
print(
    f"RAYTRACED_DEVICE={chosen_backend} | Scene={s.name} | Engine={s.render.engine} | Samples={samples_info} | "
    f"Scale={s.render.resolution_percentage}% | Compositor=CPU | UseComp={s.render.use_compositing} | "
    f"View={s.view_settings.view_transform}/{s.view_settings.look} | "
    f"Format={s.render.image_settings.file_format}({s.render.image_settings.color_depth})",
    flush=True,
)
ext = ".exr" if "OPEN_EXR" in s.render.image_settings.file_format else ".png"

if args.mode == "bench":
    tf = args.bench_frame if args.bench_frame != -999999 else int((s.frame_start + s.frame_end) // 2)
    s.frame_set(tf)
    out_p = os.path.join(args.out_dir, f"bench_preview{ext}")
    s.render.filepath = out_p
    t0 = time.time()
    bpy.ops.render.render(write_still=True, scene=s.name)
    actual_p = out_p if os.path.isfile(out_p) else (out_p + ext)
    print(f"BENCH_READY|{actual_p}|{tf}|{time.time() - t0:.3f}", flush=True)
else:
    for fnum in json.loads(args.frames_json):
        if args.pause_flag and os.path.exists(args.pause_flag):
            print("PAUSED_WAITING", flush=True)
            while os.path.exists(args.pause_flag):
                time.sleep(0.5)
            print("RESUMED_RUNNING", flush=True)
        fname = f"{int(fnum):04d}{ext}"
        final_p = os.path.join(args.out_dir, fname)
        tmp_p = os.path.join(args.out_dir, f".tmp_{fname}")
        print(f"FRAME_START|{int(fnum)}|{fname}", flush=True)
        s.frame_set(int(fnum))
        s.render.filepath = tmp_p
        t0 = time.time()
        bpy.ops.render.render(write_still=True, scene=s.name)
        actual_tmp = tmp_p if os.path.isfile(tmp_p) else (tmp_p + ext)
        if not os.path.isfile(actual_tmp):
            raise RuntimeError(f"Render frame {fnum} tidak menghasilkan file {actual_tmp}")
        os.replace(actual_tmp, final_p)
        print(f"FRAME_READY|{final_p}|{fname}|{int(fnum)}|{time.time() - t0:.3f}", flush=True)

import json
import os
import bpy

target_scene = os.environ.get("RENDER_STUDIO_SCENE_NAME", "").strip()
if target_scene:
    if target_scene not in bpy.data.scenes:
        raise RuntimeError(
            f"Scene '{target_scene}' tidak ditemukan. Pilihan yang ada: {[sc.name for sc in bpy.data.scenes]}"
        )
    s = bpy.data.scenes[target_scene]
else:
    s = bpy.context.scene
vl = s.view_layers[0] if len(s.view_layers) > 0 else bpy.context.view_layer


def is_obj_visible_render(obj):
    return (not obj.hide_render) and (obj.name in vl.objects)


cameras = []
for obj in s.objects:
    if obj.type == "CAMERA":
        cameras.append(
            {
                "name": obj.name,
                "hide_render": bool(obj.hide_render),
                "renderable": is_obj_visible_render(obj),
                "is_active": bool(s.camera and s.camera.name == obj.name),
                "lens": float(obj.data.lens) if obj.data else 0.0,
            }
        )
cameras.sort(key=lambda c: (not c["is_active"], not c["renderable"], c["name"]))

markers = [
    {"frame": int(m.frame), "name": m.name, "camera": m.camera.name}
    for m in sorted(s.timeline_markers, key=lambda x: x.frame)
    if m.camera is not None
]
renderable_cams = [c for c in cameras if c["renderable"]]
distinct_marker_cams = sorted(set(m["camera"] for m in markers))

if len(markers) >= 2 and len(distinct_marker_cams) >= 2:
    multi_cam_mode = "TIMELINE_MARKERS"
elif len(renderable_cams) >= 2:
    multi_cam_mode = "MULTI_CAMERA_LOOP"
else:
    multi_cam_mode = "SINGLE_CAMERA"

comp_nodes, undefined_nodes, output_file_nodes, visited = [], [], [], set()


def walk_tree(tree, prefix=""):
    if tree is None or id(tree) in visited:
        return
    visited.add(id(tree))
    for n in tree.nodes:
        comp_nodes.append(f"{prefix}{n.bl_idname}")
        if n.bl_idname == "NodeUndefined" or getattr(n, "type", "") == "UNDEFINED":
            undefined_nodes.append({"name": n.name, "bl_idname": n.bl_idname})
        if n.bl_idname == "CompositorNodeOutputFile" or getattr(n, "type", "") == "OUTPUT_FILE":
            output_file_nodes.append({"name": n.name, "base_path": getattr(n, "base_path", "")})
        sub = getattr(n, "node_tree", None)
        if sub is not None:
            walk_tree(sub, prefix + n.name + "/")


nt4 = getattr(s, "node_tree", None)
nt5 = getattr(s, "compositing_node_group", None)
walk_tree(nt4, "node_tree/")
if nt5 is not None and nt5 != nt4:
    walk_tree(nt5, "compositing_node_group/")

vse_audio_strips = 0
if s.sequence_editor:
    strips = getattr(s.sequence_editor, "strips_all", None) or getattr(s.sequence_editor, "sequences_all", [])
    vse_audio_strips = sum(1 for sq in strips if getattr(sq, "type", "") == "SOUND")

missing_images, packed_images, external_found = [], 0, 0
for img in bpy.data.images:
    if img.source in ("GENERATED", "VIEWER") or img.name == "Render Result":
        continue
    if img.packed_file is not None or len(getattr(img, "packed_files", [])) > 0:
        packed_images += 1
    else:
        abs_p = bpy.path.abspath(img.filepath)
        if abs_p and os.path.exists(abs_p):
            external_found += 1
        else:
            missing_images.append({"name": img.name, "filepath": img.filepath})

missing_libs = [
    lib.filepath for lib in bpy.data.libraries if not os.path.exists(bpy.path.abspath(lib.filepath))
]

audit = {
    "blender_running_version": bpy.app.version_string,
    "scene_name": s.name,
    "available_scenes": [sc.name for sc in bpy.data.scenes],
    "render_engine": s.render.engine,
    "resolution_x": int(s.render.resolution_x),
    "resolution_y": int(s.render.resolution_y),
    "resolution_percentage": int(s.render.resolution_percentage),
    "fps": float(s.render.fps / max(1e-6, s.render.fps_base)),
    "frame_start": int(s.frame_start),
    "frame_end": int(s.frame_end),
    "frame_step": int(s.frame_step),
    "cycles_samples": int(getattr(s.cycles, "samples", 0)),
    "view_transform": s.view_settings.view_transform,
    "look": s.view_settings.look,
    "exposure": float(s.view_settings.exposure),
    "file_format": s.render.image_settings.file_format,
    "color_depth": s.render.image_settings.color_depth,
    "use_motion_blur": bool(s.render.use_motion_blur),
    "use_compositing": bool(getattr(s.render, "use_compositing", True)),
    "has_compositor_tree": bool(nt4 is not None or nt5 is not None),
    "compositor_node_count": len(comp_nodes),
    "compositor_undefined_nodes": undefined_nodes,
    "compositor_output_file_nodes": output_file_nodes,
    "cameras": cameras,
    "renderable_camera_names": [c["name"] for c in renderable_cams],
    "timeline_camera_markers": markers,
    "multi_cam_mode": multi_cam_mode,
    "vse_audio_strips": vse_audio_strips,
    "packed_images": packed_images,
    "external_images_found": external_found,
    "missing_images": missing_images,
    "missing_libraries": missing_libs,
}

out_path = os.environ["RENDER_STUDIO_AUDIT_OUT"]
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(audit, f, indent=2)

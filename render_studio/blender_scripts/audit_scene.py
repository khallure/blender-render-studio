import json
import os
import bpy

target_scene = os.environ.get("RENDER_STUDIO_SCENE_NAME", "").strip()
if target_scene:
    if target_scene not in bpy.data.scenes:
        raise RuntimeError(
            f"Scene '{target_scene}' not found. Available: {[sc.name for sc in bpy.data.scenes]}"
        )
    s = bpy.data.scenes[target_scene]
else:
    s = bpy.context.scene


def _scene_summary(sc):
    vl = sc.view_layers[0] if len(sc.view_layers) > 0 else bpy.context.view_layer
    cams = []
    for obj in sc.objects:
        if obj.type == "CAMERA":
            cams.append(
                {
                    "name": obj.name,
                    "hide_render": bool(obj.hide_render),
                    "renderable": bool((not obj.hide_render) and (vl is None or obj.name in vl.objects)),
                    "is_active": bool(sc.camera and sc.camera.name == obj.name),
                    "lens": float(obj.data.lens) if obj.data else 0.0,
                }
            )
    cams.sort(key=lambda c: (not c["is_active"], not c["renderable"], c["name"]))
    markers = [
        {"frame": int(m.frame), "name": m.name, "camera": m.camera.name}
        for m in sorted(sc.timeline_markers, key=lambda x: x.frame)
        if m.camera is not None
    ]
    rcams = [c for c in cams if c["renderable"]]
    dmcams = sorted(set(m["camera"] for m in markers))
    if len(markers) >= 2 and len(dmcams) >= 2:
        mc_mode = "TIMELINE_MARKERS"
    elif len(rcams) >= 2:
        mc_mode = "MULTI_CAMERA_LOOP"
    else:
        mc_mode = "SINGLE_CAMERA"

    nt4 = getattr(sc, "node_tree", None)
    nt5 = getattr(sc, "compositing_node_group", None)
    c_nodes, undef_nodes, out_nodes, vis = [], [], [], set()

    def _walk(tree, prefix=""):
        if tree is None or id(tree) in vis:
            return
        vis.add(id(tree))
        for n in tree.nodes:
            c_nodes.append(f"{prefix}{n.bl_idname}")
            if n.bl_idname == "NodeUndefined" or getattr(n, "type", "") == "UNDEFINED":
                undef_nodes.append({"name": n.name, "bl_idname": n.bl_idname})
            if n.bl_idname == "CompositorNodeOutputFile" or getattr(n, "type", "") == "OUTPUT_FILE":
                out_nodes.append({"name": n.name, "base_path": getattr(n, "base_path", "")})
            sub = getattr(n, "node_tree", None)
            if sub is not None:
                _walk(sub, prefix + n.name + "/")

    _walk(nt4, "node_tree/")
    if nt5 is not None and nt5 != nt4:
        _walk(nt5, "compositing_node_group/")

    vse_audio = 0
    if sc.sequence_editor:
        strips = getattr(sc.sequence_editor, "strips_all", None) or getattr(sc.sequence_editor, "sequences_all", [])
        vse_audio = sum(1 for sq in strips if getattr(sq, "type", "") == "SOUND")

    eevee_samples = int(getattr(getattr(sc, "eevee", None), "taa_render_samples", 0))
    use_file_output = bool(getattr(sc.render, "use_file_output", True))
    return {
        "scene_name": sc.name,
        "cameras": cams,
        "renderable_camera_names": [c["name"] for c in rcams],
        "timeline_camera_markers": markers,
        "multi_cam_mode": mc_mode,
        "view_layers": [v.name for v in sc.view_layers],
        "active_view_layer": vl.name if vl is not None else "",
        "render_engine": sc.render.engine,
        "resolution_x": int(sc.render.resolution_x),
        "resolution_y": int(sc.render.resolution_y),
        "resolution_percentage": int(sc.render.resolution_percentage),
        "fps": float(sc.render.fps / max(1e-6, sc.render.fps_base)),
        "frame_start": int(sc.frame_start),
        "frame_end": int(sc.frame_end),
        "frame_step": int(sc.frame_step),
        "cycles_samples": int(getattr(sc.cycles, "samples", 0)),
        "eevee_samples": eevee_samples,
        "view_transform": sc.view_settings.view_transform,
        "look": sc.view_settings.look,
        "exposure": float(sc.view_settings.exposure),
        "file_format": sc.render.image_settings.file_format,
        "color_depth": sc.render.image_settings.color_depth,
        "use_motion_blur": bool(sc.render.use_motion_blur),
        "use_compositing": bool(getattr(sc.render, "use_compositing", True)),
        "use_file_output": use_file_output,
        "output_filepath": str(sc.render.filepath or ""),
        "has_compositor_tree": bool(nt4 is not None or nt5 is not None),
        "compositor_node_count": len(c_nodes),
        "compositor_undefined_nodes": undef_nodes,
        "compositor_output_file_nodes": out_nodes,
        "vse_audio_strips": vse_audio,
    }


primary = _scene_summary(s)
scenes_detail = {sc.name: _scene_summary(sc) for sc in bpy.data.scenes}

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

bv = tuple(getattr(bpy.data, "version", bpy.app.version))
audit = {
    "blender_running_version": bpy.app.version_string,
    "blend_file_version": [int(bv[0]), int(bv[1]), int(bv[2]) if len(bv) > 2 else 0],
    "available_scenes": [sc.name for sc in bpy.data.scenes],
    "scenes_detail": scenes_detail,
    **primary,
    "packed_images": packed_images,
    "external_images_found": external_found,
    "missing_images": missing_images,
    "missing_libraries": missing_libs,
}

out_path = os.environ["RENDER_STUDIO_AUDIT_OUT"]
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(audit, f, indent=2)

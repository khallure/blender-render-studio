bl_info = {
    "name": "rak-render Bridge",
    "author": "Rakha Achmad",
    "version": (5, 0, 1),
    "blender": (4, 0, 0),
    "location": "Properties > Render > rak-render",
    "description": "Send .blend projects directly from Blender (Pack All + Save + Scene Metadata) to rak-render or Google Colab GPU.",
    "category": "Render",
}

import json
import os
import urllib.error
import urllib.request
import webbrowser
import bpy


COLAB_NOTEBOOK_URL = (
    "https://colab.research.google.com/github/khallure/blender-render-studio/"
    "blob/main/Blender_Render_Studio.ipynb"
)


class BRSSettings(bpy.types.PropertyGroup):
    auto_pack_and_save: bpy.props.BoolProperty(
        name="Auto Pack Textures & Save",
        description="Pack external textures/images into .blend and save before queueing",
        default=True,
    )
    output_folder: bpy.props.StringProperty(
        name="Output Folder",
        description="Local PC path, G:\\My Drive folder, or Google Drive folder link",
        subtype="DIR_PATH",
        default="",
    )
    preset: bpy.props.EnumProperty(
        name="Quality Preset",
        items=[
            ("opsi_a_studio", "Studio 16-bit (128 samples, AgX)", ""),
            ("draft_fast", "Fast Draft (48 samples, 8-bit)", ""),
            ("ultra_final", "Ultra Final (256 samples, 16-bit)", ""),
            ("preserve_blend", "Use .blend File Settings", ""),
        ],
        default="opsi_a_studio",
    )
    ui_url: bpy.props.StringProperty(
        name="Local Studio URL",
        default="http://127.0.0.1:8765",
    )
    lan_pin: bpy.props.StringProperty(
        name="LAN PIN (Optional)",
        default="",
        subtype="PASSWORD",
    )


def _prepare_blend_file(context, report_fn):
    props = context.scene.brs_bridge
    if not bpy.data.filepath:
        report_fn({"ERROR"}, "Please save this .blend file first (Ctrl+S) before sending.")
        return ""
    if props.auto_pack_and_save:
        try:
            bpy.ops.file.pack_all()
        except Exception as e:
            report_fn({"WARNING"}, f"Some external resources could not be packed: {e}")
        bpy.ops.wm.save_mainfile()
    return bpy.data.filepath


class BRS_OT_send_local_ui(bpy.types.Operator):
    bl_idname = "render_studio.send_local_ui"
    bl_label = "Send to rak-render"
    bl_description = "Pack textures, save, and append this file with scene metadata to the rak-render queue"

    def execute(self, context):
        blend_path = _prepare_blend_file(context, self.report)
        if not blend_path:
            return {"CANCELLED"}
        props = context.scene.brs_bridge
        sc = context.scene
        vl = getattr(context, "view_layer", None)
        base_url = props.ui_url.strip().rstrip("/")
        out_path = props.output_folder.strip() or os.path.join(
            os.path.dirname(blend_path), "RENDER_" + os.path.splitext(os.path.basename(blend_path))[0]
        )
        payload = {
            "label": os.path.splitext(os.path.basename(blend_path))[0],
            "input": blend_path,
            "output": out_path,
            "preset": props.preset,
            "camera_mode": "auto",
            "camera_name": sc.camera.name if sc.camera else "",
            "scene_name": sc.name,
            "view_layer": vl.name if vl else "",
            "frames": f"{sc.frame_start}..{sc.frame_end}",
            "frame_step": int(getattr(sc, "frame_step", 1)),
            "resolution_x": int(sc.render.resolution_x),
            "resolution_y": int(sc.render.resolution_y),
            "resolution_scale": int(sc.render.resolution_percentage),
            "render_engine": sc.render.engine,
        }
        headers = {"Content-Type": "application/json"}
        if props.lan_pin.strip():
            headers["X-BRS-Pin"] = props.lan_pin.strip()

        req = urllib.request.Request(
            f"{base_url}/api/queue/append",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.report({"INFO"}, f"Added to rak-render queue (queued: {data.get('queued', 1)})!")
            webbrowser.open(base_url)
            return {"FINISHED"}
        except urllib.error.HTTPError as e:
            self.report({"ERROR"}, f"Rejected by rak-render ({e.code}). Check LAN PIN if LAN mode is active.")
            return {"CANCELLED"}
        except Exception:
            context.window_manager.clipboard = blend_path
            self.report(
                {"WARNING"},
                "rak-render app is not running. Launch it first (the .blend path has been copied to clipboard).",
            )
            return {"CANCELLED"}


class BRS_OT_open_colab(bpy.types.Operator):
    bl_idname = "render_studio.open_colab"
    bl_label = "Open Google Colab GPU"
    bl_description = "Pack textures, save, copy file path, and open the Google Colab render notebook"

    def execute(self, context):
        blend_path = _prepare_blend_file(context, self.report)
        if not blend_path:
            return {"CANCELLED"}
        context.window_manager.clipboard = blend_path
        webbrowser.open(COLAB_NOTEBOOK_URL)
        self.report({"INFO"}, "Colab opened in browser! Upload or use Auto-Bridge from rak-render.")
        return {"FINISHED"}


class BRS_PT_render_panel(bpy.types.Panel):
    bl_label = "rak-render"
    bl_idname = "BRS_PT_render_panel"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"

    def draw(self, context):
        layout = self.layout
        props = context.scene.brs_bridge
        layout.prop(props, "auto_pack_and_save")
        layout.prop(props, "output_folder")
        layout.prop(props, "preset")
        col = layout.column(align=True)
        col.operator("render_studio.send_local_ui", icon="RENDER_ANIMATION")
        col.operator("render_studio.open_colab", icon="URL")
        box = layout.box()
        box.prop(props, "ui_url")
        box.prop(props, "lan_pin")


def _menu_draw(self, context):
    self.layout.separator()
    self.layout.operator("render_studio.send_local_ui", icon="RENDER_ANIMATION")
    self.layout.operator("render_studio.open_colab", icon="URL")


_CLASSES = (
    BRSSettings,
    BRS_OT_send_local_ui,
    BRS_OT_open_colab,
    BRS_PT_render_panel,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.brs_bridge = bpy.props.PointerProperty(type=BRSSettings)
    bpy.types.TOPBAR_MT_render.append(_menu_draw)


def unregister():
    bpy.types.TOPBAR_MT_render.remove(_menu_draw)
    if hasattr(bpy.types.Scene, "brs_bridge"):
        del bpy.types.Scene.brs_bridge
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

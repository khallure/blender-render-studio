bl_info = {
    "name": "Blender Render Studio Bridge",
    "author": "Rakha Achmad",
    "version": (2, 0, 0),
    "blender": (4, 0, 0),
    "location": "Properties > Render > Blender Render Studio",
    "description": "Kirim project .blend langsung dari dalam Blender (Pack All + Save) ke Blender Render Studio UI atau Google Colab GPU.",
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
        name="Pack Tekstur + Save Otomatis",
        description="Kemas semua tekstur/gambar ke dalam .blend dan simpan dulu supaya tidak hilang saat render",
        default=True,
    )
    output_folder: bpy.props.StringProperty(
        name="Folder Tujuan",
        description="Path folder PC lokal, G:\\My Drive, atau link Folder Google Drive",
        subtype="DIR_PATH",
        default="",
    )
    preset: bpy.props.EnumProperty(
        name="Preset Kualitas",
        items=[
            ("opsi_a_studio", "Opsi A Studio (128 samples, 16-bit AgX)", ""),
            ("draft_fast", "Draft Cepat (48 samples, 8-bit)", ""),
            ("ultra_final", "Ultra Final (256 samples, 16-bit)", ""),
            ("preserve_blend", "Ikuti Setting Asli .blend", ""),
        ],
        default="opsi_a_studio",
    )
    ui_url: bpy.props.StringProperty(
        name="URL Studio Lokal",
        default="http://127.0.0.1:8765",
    )
    lan_pin: bpy.props.StringProperty(
        name="PIN LAN (Opsional)",
        default="",
        subtype="PASSWORD",
    )


def _prepare_blend_file(context, report_fn):
    props = context.scene.brs_bridge
    if not bpy.data.filepath:
        report_fn({"ERROR"}, "Simpan file .blend ini dulu (Ctrl+S) sebelum dikirim.")
        return ""
    if props.auto_pack_and_save:
        try:
            bpy.ops.file.pack_all()
        except Exception as e:
            report_fn({"WARNING"}, f"Sebagian resource gagal di-pack: {e}")
        bpy.ops.wm.save_mainfile()
    return bpy.data.filepath


class BRS_OT_send_local_ui(bpy.types.Operator):
    bl_idname = "render_studio.send_local_ui"
    bl_label = "Kirim ke Render Studio UI Lokal"
    bl_description = "Pack tekstur, save, lalu tambahkan file ini ke antrean Web UI Render Studio lokal"

    def execute(self, context):
        blend_path = _prepare_blend_file(context, self.report)
        if not blend_path:
            return {"CANCELLED"}
        props = context.scene.brs_bridge
        base_url = props.ui_url.strip().rstrip("/")
        out_path = props.output_folder.strip() or os.path.join(os.path.dirname(blend_path), "RENDERED")
        payload = {
            "label": os.path.splitext(os.path.basename(blend_path))[0],
            "input": blend_path,
            "output": out_path,
            "preset": props.preset,
            "camera_mode": "auto",
            "frames": f"{context.scene.frame_start}..{context.scene.frame_end}",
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
            self.report({"INFO"}, f"Berhasil masuk antrean Web UI (total pending: {data.get('queued', 1)})!")
            webbrowser.open(base_url)
            return {"FINISHED"}
        except urllib.error.HTTPError as e:
            self.report({"ERROR"}, f"Ditolak Web UI ({e.code}). Cek PIN LAN jika memakai mode LAN.")
            return {"CANCELLED"}
        except Exception:
            context.window_manager.clipboard = blend_path
            self.report(
                {"WARNING"},
                "Web UI belum terbuka. Jalankan Buka_Render_Studio.bat terlebih dulu (path .blend sudah dicopy).",
            )
            return {"CANCELLED"}


class BRS_OT_open_colab(bpy.types.Operator):
    bl_idname = "render_studio.open_colab"
    bl_label = "Buka Google Colab GPU (1-Klik)"
    bl_description = "Pack tekstur, save, salin path file, lalu buka notebook Google Colab 1-klik"

    def execute(self, context):
        blend_path = _prepare_blend_file(context, self.report)
        if not blend_path:
            return {"CANCELLED"}
        context.window_manager.clipboard = blend_path
        webbrowser.open(COLAB_NOTEBOOK_URL)
        self.report({"INFO"}, "Colab 1-Klik dibuka di browser! Pilih UPLOAD_LOKAL atau upload file .blend ini ke Drive.")
        return {"FINISHED"}


class BRS_PT_render_panel(bpy.types.Panel):
    bl_label = "Blender Render Studio v2.0"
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

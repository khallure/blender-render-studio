# -*- mode: python ; coding: utf-8 -*-
import os

SPEC_DIR = os.path.abspath(SPECPATH)
REPO_ROOT = os.path.dirname(SPEC_DIR)

a = Analysis(
    [os.path.join(SPEC_DIR, "launch_desktop.py")],
    pathex=[REPO_ROOT],
    binaries=[],
    datas=[
        (os.path.join(REPO_ROOT, "render_studio", "blender_scripts"), os.path.join("render_studio", "blender_scripts")),
        (os.path.join(REPO_ROOT, "render_studio", "ui"), os.path.join("render_studio", "ui")),
        (os.path.join(REPO_ROOT, "blender_addon", "send_to_render_studio.py"), "blender_addon"),
    ],
    hiddenimports=[
        "zstandard",
        "webview",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "clr",
        "pythonnet",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RakRender",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(SPEC_DIR, "app_icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="RakRender",
)

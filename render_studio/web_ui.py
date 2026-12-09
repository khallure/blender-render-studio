from __future__ import annotations

from collections import deque
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from typing import Any, Callable, Deque, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL, __version__
from .bridge import (
    detect_drive_roots,
    ensure_bridge_folder,
    load_desktop_settings,
    save_desktop_settings,
    scan_bridge_output_progress,
    stage_jobs_for_colab_bridge,
)
from .cli import build_colab_instructions, generate_batch_script
from .config import (
    GuardConfig,
    JobSpec,
    infer_label_from_input,
    job_from_dict,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, run_queue
from .environment import (
    execute_post_render_action,
    get_live_hardware_stats,
    install_blender_addon_to_local_blenders,
    run_doctor,
    scan_blend_folder,
)
from .notebook_builder import build_notebook
from .notifier import NotifierConfig, RemoteNotifier
from .session import SessionStore
from .updater import (
    RELEASES_PAGE_URL,
    check_for_updates,
    download_installer,
    launch_installer_update,
)


_PIN_LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Blender Render Studio — LAN PIN</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 20px; min-height: 100vh;
    background: #161616; color: #e0e0e0;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    display: flex; align-items: center; justify-content: center;
  }
  .box {
    background: #1e1e1e; border: 1px solid #323232; border-radius: 6px;
    padding: 22px; max-width: 360px; width: 100%;
  }
  .badge {
    display: inline-block; padding: 2px 7px; border-radius: 3px;
    background: #262626; border: 1px solid #484848;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px; color: #e0e0e0;
    margin-bottom: 10px;
  }
  h2 { margin: 0 0 6px 0; font-size: 16px; font-weight: 600; }
  p { margin: 0 0 14px 0; color: #9a9a9a; font-size: 12.5px; line-height: 1.45; }
  input {
    width: 100%; padding: 10px 12px; border-radius: 4px;
    border: 1px solid #323232; background: #141414; color: #e0e0e0;
    font-size: 16px; letter-spacing: 4px; text-align: center;
    margin-bottom: 12px; outline: none;
  }
  input:focus { border-color: #2d8ceb; }
  button {
    width: 100%; padding: 9px 12px; border-radius: 4px; border: 0;
    background: #2d8ceb; color: #ffffff; font-weight: 600; font-size: 13px; cursor: pointer;
  }
  button:hover { background: #3b99f5; }
  .err {
    background: rgba(212, 91, 91, 0.14); border: 1px solid rgba(212, 91, 91, 0.45);
    color: #f0a1a1; border-radius: 4px; padding: 7px 10px; font-size: 12px; margin-bottom: 10px;
  }
</style>
</head>
<body>
  <form class="box" method="GET" action="/">
    <span class="badge">BRS LAN</span>
    <h2>Blender Render Studio</h2>
    <p>Enter the 4-digit PIN shown on your PC screen to open the render control panel.</p>
    __ERR__
    <input name="pin" type="password" inputmode="numeric" maxlength="12" placeholder="••••" autofocus required />
    <button type="submit">Open Render Queue</button>
  </form>
</body>
</html>
"""


_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Blender Render Studio v__VER__</title>
<style>
  :root {
    --bg: #161616;
    --surface: #1e1e1e;
    --surface-2: #262626;
    --surface-3: #303030;
    --input: #141414;
    --border: #323232;
    --border-strong: #484848;
    --text: #e0e0e0;
    --text-dim: #9a9a9a;
    --text-muted: #6e6e6e;
    --accent: #2d8ceb;
    --accent-hover: #3b99f5;
    --ok: #5ab568;
    --warn: #d4a243;
    --err: #d45b5b;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); }
  body {
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    font-size: 12.5px;
    line-height: 1.4;
    padding: 12px 16px 24px;
  }
  .hidden { display: none !important; }
  .num { font-variant-numeric: tabular-nums; }
  .wrap { max-width: 1180px; margin: 0 auto; }

  /* Top Application Bar */
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    padding: 8px 12px; margin-bottom: 10px;
  }
  .brand { display: flex; align-items: center; gap: 9px; }
  .brand-mark {
    display: inline-flex; align-items: center; justify-content: center;
    padding: 3px 7px; border-radius: 4px;
    background: var(--surface-2); border: 1px solid var(--border-strong);
    color: var(--text); font-size: 11px; font-weight: 700; letter-spacing: 0.6px;
  }
  .brand-title { font-size: 14px; font-weight: 600; margin: 0; color: var(--text); }
  .ver-tag { font-size: 11px; color: var(--text-muted); margin-left: 2px; font-weight: 500; }

  .mode-tabs {
    display: inline-flex; background: var(--input); border: 1px solid var(--border);
    border-radius: 4px; padding: 2px; gap: 2px;
  }
  .mode-tab {
    border: 0; background: transparent; color: var(--text-dim);
    padding: 5px 12px; border-radius: 3px; cursor: pointer;
    font-size: 12px; font-weight: 600; transition: background .12s, color .12s;
  }
  .mode-tab:hover { color: var(--text); background: var(--surface-2); }
  .mode-tab.active { background: var(--accent); color: #ffffff; }

  .top-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .chip {
    display: inline-flex; align-items: center; gap: 5px;
    background: var(--input); border: 1px solid var(--border);
    border-radius: 4px; padding: 4px 8px;
    font-size: 11.5px; color: var(--text-dim); white-space: nowrap;
  }
  .chip-ok { border-color: rgba(90, 181, 104, 0.45); color: #a7deb0; }

  /* Notices & Banners */
  .notice {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--surface); border: 1px solid var(--border); border-left: 3px solid var(--warn);
    border-radius: 4px; padding: 7px 10px; margin-bottom: 10px;
    font-size: 12px; color: var(--text-dim);
  }
  .notice-info { border-left-color: var(--accent); color: var(--text); }
  .notice-warn { border-left-color: var(--warn); color: #e2c88d; }
  .notice-close {
    background: transparent; border: 0; color: var(--text-muted);
    cursor: pointer; font-size: 14px; line-height: 1; padding: 2px 4px;
  }
  .notice-close:hover { color: var(--text); }

  /* Panels (After Effects style) */
  .panel {
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    margin-bottom: 10px; overflow: visible;
  }
  .panel-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    background: var(--surface-2); border-bottom: 1px solid var(--border);
    padding: 7px 12px; border-radius: 5px 5px 0 0;
  }
  .panel-title { font-size: 12px; font-weight: 600; letter-spacing: 0.2px; color: var(--text); }
  .panel-body { padding: 10px 12px; }

  /* Buttons & Inputs */
  .row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .nowrap { flex-wrap: nowrap; }
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
    background: var(--surface-2); color: var(--text);
    border: 1px solid var(--border); border-radius: 4px;
    padding: 6px 10px; font-size: 12px; font-weight: 600; font-family: inherit;
    cursor: pointer; text-decoration: none; white-space: nowrap;
    transition: background .12s, border-color .12s;
  }
  .btn:hover:not(:disabled) { background: var(--surface-3); border-color: var(--border-strong); }
  .btn:disabled { opacity: 0.42; cursor: not-allowed; }
  .btn-sm { padding: 4px 8px; font-size: 11.5px; }
  .btn-xs { padding: 3px 6px; font-size: 11px; }
  .btn-primary { background: var(--accent); border-color: var(--accent); color: #ffffff; }
  .btn-primary:hover:not(:disabled) { background: var(--accent-hover); border-color: var(--accent-hover); }
  .btn-warn { background: #3a301d; border-color: rgba(212, 162, 67, 0.5); color: #f0cf8b; }
  .btn-warn:hover:not(:disabled) { background: #483b22; }
  .btn-ok { background: #1e3522; border-color: rgba(90, 181, 104, 0.5); color: #a7deb0; }
  .btn-ok:hover:not(:disabled) { background: #26422b; }
  .btn-danger { background: #382020; border-color: rgba(212, 91, 91, 0.5); color: #f0a1a1; }
  .btn-danger:hover:not(:disabled) { background: #492828; }
  .btn-ghost { background: transparent; border-color: transparent; color: var(--text-dim); }
  .btn-ghost:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border); color: var(--text); }

  label.field-label {
    display: block; font-size: 11px; font-weight: 600; color: var(--text-dim);
    margin-bottom: 4px;
  }
  input[type="text"], input:not([type]), input[type="number"], input[type="password"], select, textarea {
    width: 100%; background: var(--input); color: var(--text);
    border: 1px solid var(--border); border-radius: 4px;
    padding: 5px 8px; font-size: 12px; font-family: inherit; outline: none;
    transition: border-color .12s;
  }
  input:focus, select:focus, textarea:focus { border-color: var(--accent); }
  input[type="checkbox"] { width: auto; accent-color: var(--accent); cursor: pointer; margin: 0; }
  .check-label { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: var(--text-dim); cursor: pointer; }

  /* Dropdown Menus */
  .dropdown { position: relative; display: inline-block; }
  .dropdown-menu {
    position: absolute; right: 0; top: calc(100% + 4px); z-index: 40;
    min-width: 185px; background: var(--surface-2); border: 1px solid var(--border-strong);
    border-radius: 4px; padding: 4px; box-shadow: 0 8px 20px rgba(0, 0, 0, 0.45);
  }
  .dropdown-menu.left { right: auto; left: 0; }
  .dropdown-item {
    display: block; width: 100%; text-align: left;
    background: transparent; border: 0; color: var(--text);
    padding: 6px 9px; border-radius: 3px; font-size: 12px; cursor: pointer; font-family: inherit;
  }
  .dropdown-item:hover { background: var(--accent); color: #ffffff; }
  .popover-card {
    position: absolute; left: 0; bottom: calc(100% + 6px); z-index: 40;
    min-width: 245px; background: var(--surface-2); border: 1px solid var(--border-strong);
    border-radius: 5px; padding: 10px; box-shadow: 0 8px 20px rgba(0, 0, 0, 0.45);
    display: flex; flex-direction: column; gap: 8px;
  }

  /* Job Items */
  .job-row {
    background: #191919; border: 1px solid var(--border); border-radius: 5px;
    padding: 9px 10px; margin-bottom: 8px;
  }
  .job-row.disabled { opacity: 0.55; }
  .job-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; flex-wrap: wrap; margin-bottom: 8px;
  }
  .job-idx { font-size: 12px; font-weight: 700; color: var(--text-dim); min-width: 22px; }
  .job-label-input { width: 160px !important; padding: 3px 7px !important; font-weight: 600; }
  .status-dot { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--text-dim); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--text-muted); display: inline-block; }
  .dot-ok { background: var(--ok); }
  .dot-bad { background: var(--warn); }

  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .grid-adv { display: grid; grid-template-columns: 1.1fr 1fr 0.6fr 0.6fr 0.9fr 0.6fr; gap: 8px; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); }
  .split { display: grid; grid-template-columns: 1.25fr 0.75fr; gap: 10px; }
  @media (max-width: 900px) {
    .grid2, .split, .grid-adv { grid-template-columns: 1fr; }
  }

  .job-subbar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    margin-top: 8px; padding-top: 8px; border-top: 1px solid #282828;
  }
  .adv-summary { font-size: 11px; color: var(--text-muted); }

  /* Queue Footer Control Bar */
  .queue-footer {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; flex-wrap: wrap;
    margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border);
  }

  /* Colab Integration Panel */
  .quick-box {
    display: flex; align-items: center; gap: 8px;
    background: #121212; border: 1px solid var(--border); border-radius: 4px;
    padding: 6px 8px; margin-top: 6px;
  }
  .quick-code {
    flex: 1; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 11.5px; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }

  /* Progress & Console HUD */
  .hud-grid {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 8px;
  }
  .hud-cell {
    background: #141414; border: 1px solid var(--border); border-radius: 4px; padding: 6px 8px;
  }
  .hud-k { font-size: 10.5px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.4px; }
  .hud-v { font-size: 13px; font-weight: 600; color: var(--text); margin-top: 2px; }
  .progress-track {
    width: 100%; height: 5px; background: #121212; border: 1px solid var(--border);
    border-radius: 3px; overflow: hidden; margin-bottom: 8px;
  }
  .progress-fill {
    height: 100%; width: 0%; background: var(--accent); transition: width .25s ease;
  }
  pre.console {
    margin: 0; background: #121212; border: 1px solid var(--border); border-radius: 4px;
    padding: 8px 10px; max-height: 210px; min-height: 140px; overflow: auto;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11.5px;
    color: #cfcfcf; white-space: pre-wrap; word-break: break-word;
  }
  .preview-box {
    background: #121212; border: 1px solid var(--border); border-radius: 4px;
    min-height: 224px; height: calc(100% - 2px);
    display: flex; align-items: center; justify-content: center; overflow: hidden;
  }
  .preview-box img { max-width: 100%; max-height: 260px; object-fit: contain; display: block; }

  /* Collapsible Drawers */
  details.drawer {
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px; margin-bottom: 10px;
  }
  details.drawer summary {
    list-style: none; cursor: pointer;
    background: var(--surface-2); padding: 8px 12px; font-size: 12px; font-weight: 600;
    border-radius: 5px; display: flex; align-items: center; justify-content: space-between;
  }
  details.drawer[open] summary { border-bottom: 1px solid var(--border); border-radius: 5px 5px 0 0; }
  .drawer-body { padding: 10px 12px; }
  .grid3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
  @media (max-width: 820px) { .grid3, .hud-grid { grid-template-columns: 1fr 1fr; } }

  table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--text-dim); font-weight: 600; }
  .dim { color: var(--text-dim); font-size: 11.5px; }
  .muted { color: var(--text-muted); font-size: 11.5px; }

  /* Full-Window Drag & Drop Overlay */
  .drop-overlay {
    position: fixed; inset: 0; z-index: 90;
    background: rgba(22, 22, 22, 0.88);
    border: 2px dashed var(--accent);
    display: flex; align-items: center; justify-content: center;
    pointer-events: none;
  }
  .drop-card {
    background: var(--surface); border: 1px solid var(--border-strong);
    border-radius: 6px; padding: 18px 26px; text-align: center;
  }
  .bridge-bar {
    display: grid; grid-template-columns: 1.3fr auto auto; gap: 8px; align-items: end;
    background: #141414; border: 1px solid var(--border); border-radius: 4px;
    padding: 9px 10px; margin-bottom: 8px;
  }
  @media (max-width: 820px) { .bridge-bar { grid-template-columns: 1fr; } }
  .sync-box {
    background: #141414; border: 1px solid var(--border); border-radius: 4px;
    padding: 7px 10px; margin-top: 8px; font-size: 11.5px;
  }
  .sync-row {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; flex-wrap: wrap; padding: 3px 0;
  }
</style>
</head>
<body>
<div id="dropOverlay" class="drop-overlay hidden">
  <div class="drop-card">
    <div style="font-size:15px;font-weight:700;margin-bottom:4px;">Drop .blend files or folders here</div>
    <div class="dim">Automatically added to Render Queue with an output folder</div>
  </div>
</div>
<div class="wrap">
  <!-- Top Application Bar -->
  <div class="topbar">
    <div class="brand">
      <span class="brand-mark">BRS</span>
      <h1 class="brand-title">Blender Render Studio <span class="ver-tag">v__VER__</span></h1>
    </div>

    <div class="mode-tabs" role="tablist" aria-label="Target Compute">
      <button id="tabLocal" class="mode-tab active" type="button" onclick="setMode('local')">Local PC</button>
      <button id="tabColab" class="mode-tab" type="button" onclick="setMode('colab')">Google Colab GPU</button>
    </div>

    <div class="top-right">
      <span id="envBadge" class="chip num">Checking PC...</span>
      <span id="hwBadge" class="chip num">GPU -</span>
      __LAN_PILL__
      <button class="btn btn-sm" type="button" onclick="toggleDrawer('drawerNotifier')">Notifications</button>
      <button class="btn btn-sm" type="button" onclick="toggleDrawer('drawerHistory')">History</button>
    </div>
  </div>

  <!-- Slim Dismissible Environment Notice -->
  <div id="envWarn" class="notice notice-warn hidden">
    <span id="envWarnText"></span>
    <button class="notice-close" type="button" title="Dismiss message" onclick="document.getElementById('envWarn').classList.add('hidden')">×</button>
  </div>

  <!-- App Auto-Updater Banner -->
  <div id="updateBanner" class="notice notice-info hidden">
    <div class="row">
      <span id="updateText">New update available!</span>
      <span id="updateStatusMsg" class="dim"></span>
    </div>
    <div class="row">
      <button id="btnApplyUpdate" class="btn btn-sm btn-primary" type="button" onclick="applyAppUpdate()">Update Now</button>
      <a id="updateReleaseLink" class="btn btn-sm" href="https://github.com/khallure/blender-render-studio/releases" target="_blank" rel="noopener">Release Notes ↗</a>
      <button class="notice-close" type="button" title="Dismiss message" onclick="document.getElementById('updateBanner').classList.add('hidden')">×</button>
    </div>
  </div>

  <!-- Session Recovery Banner -->
  <div id="recoveryBanner" class="notice notice-info hidden">
    <span id="recoveryText">An unfinished render session was found.</span>
    <div class="row">
      <button class="btn btn-sm btn-primary" type="button" onclick="restoreSession()">Restore &amp; Resume</button>
      <button class="btn btn-sm" type="button" onclick="dismissSession()">Dismiss</button>
    </div>
  </div>

  <!-- Main Render Queue Panel -->
  <div class="panel">
    <div class="panel-head">
      <div class="row">
        <span class="panel-title">Render Queue</span>
        <span id="queueSummary" class="dim">0 active jobs</span>
      </div>
      <div class="row">
        <button class="btn btn-sm" type="button" onclick="addEmptyJob()">+ Add Job</button>
        <button class="btn btn-sm" type="button" onclick="importFolderBlends()">+ Import Folder</button>
        <div class="dropdown">
          <button class="btn btn-sm" type="button" onclick="toggleMenu('fileMenu', event)">File &amp; Export ▾</button>
          <div id="fileMenu" class="dropdown-menu hidden">
            <button class="dropdown-item" type="button" onclick="closeMenus(); loadJsonFile()">Load Queue (.JSON)</button>
            <button class="dropdown-item" type="button" onclick="closeMenus(); saveJsonFile()">Save Queue (.JSON)</button>
            <button class="dropdown-item" type="button" onclick="closeMenus(); exportBatchScript('bat')">Export Script (.BAT)</button>
            <button class="dropdown-item" type="button" onclick="closeMenus(); exportBatchScript('sh')">Export Script (.SH)</button>
          </div>
        </div>
      </div>
    </div>

    <div class="panel-body">
      <div id="jobsList"></div>

      <div class="queue-footer">
        <div class="row">
          <label class="check-label" title="Check missing textures, compositor nodes, and a benchmark frame before full render">
            <input type="checkbox" id="guardEnabled" checked onchange="saveUiPrefs()" /> Safety Guard
          </label>
          <div id="postActionWrap" class="row nowrap">
            <span class="dim">When Done:</span>
            <select id="postAction" style="width:auto;" onchange="saveUiPrefs()">
              <option value="none">Keep PC On</option>
              <option value="sleep">Sleep PC</option>
              <option value="hibernate">Hibernate PC</option>
              <option value="shutdown">Shutdown PC (60s)</option>
            </select>
          </div>
          <div class="dropdown">
            <button class="btn btn-sm" type="button" onclick="toggleMenu('settingsPopover', event)">Settings ▾</button>
            <div id="settingsPopover" class="popover-card hidden" onclick="event.stopPropagation()">
              <label class="check-label"><input type="checkbox" id="allowCpu" onchange="saveUiPrefs()" /> Allow CPU Fallback</label>
              <label class="check-label"><input type="checkbox" id="chimeEnabled" checked onchange="saveUiPrefs()" /> Play Sound When Done</label>
              <div>
                <label class="field-label">On Job Error (Batch)</label>
                <select id="onErrorPolicy" onchange="saveUiPrefs()">
                  <option value="skip">Skip &amp; Continue Queue</option>
                  <option value="stop">Stop Queue</option>
                </select>
              </div>
              <div style="border-top:1px solid var(--border);padding-top:8px;">
                <button class="btn btn-sm" style="width:100%;" type="button" onclick="closeMenus(); installBlenderAddon()">Install Blender Add-on</button>
                <button class="btn btn-sm" style="width:100%;margin-top:6px;" type="button" onclick="closeMenus(); checkForUpdate(true)">Check for Updates</button>
              </div>
            </div>
          </div>
        </div>

        <div id="pcActions" class="row">
          <button id="btnLocal" class="btn btn-primary" type="button" onclick="startLocal()">Start Render</button>
          <button id="btnPause" class="btn btn-warn hidden" type="button" onclick="pauseLocal()">Pause</button>
          <button id="btnResume" class="btn btn-ok hidden" type="button" onclick="resumeLocal()">Resume</button>
          <button id="btnStop" class="btn btn-danger hidden" type="button" onclick="stopLocal()">Stop</button>
        </div>

        <div id="colabActions" class="row hidden">
          <button id="btnBridgeSend" class="btn btn-primary" type="button" onclick="stageAndOpenColab()">Send to Drive &amp; Open Colab</button>
          <a id="colabDirectLink" class="btn" href="__COLAB_URL__" target="_blank" rel="noopener">Open Colab ↗</a>
        </div>
      </div>
    </div>
  </div>

  <!-- Colab 1-Click Auto-Bridge & Manual Fallback Panel -->
  <div id="colabBox" class="panel hidden">
    <div class="panel-head">
      <div class="row">
        <span class="panel-title">Google Colab Auto-Bridge (Zero Copy-Paste)</span>
        <span id="bridgeStatusBadge" class="status-dot"><span class="dot"></span>Checking Drive...</span>
      </div>
      <div class="row">
        <a id="colabOpenLink" class="btn btn-sm" href="__COLAB_URL__" target="_blank" rel="noopener">Open Colab ↗</a>
      </div>
    </div>
    <div class="panel-body">
      <div class="bridge-bar">
        <div>
          <label class="field-label">Drive Bridge Folder (Google Drive Desktop on PC)</label>
          <div class="row nowrap">
            <select id="bridgeRootSelect" onchange="onBridgeSelectChange()"></select>
            <button class="btn btn-sm" type="button" onclick="pickBridgeRoot()">Browse</button>
          </div>
        </div>
        <button class="btn btn-sm btn-primary" type="button" onclick="activateBridge()">Enable Bridge</button>
        <button class="btn btn-sm" type="button" onclick="openBridgeFolder()">Open Folder</button>
      </div>

      <div class="row" style="justify-content:space-between;">
        <span id="bridgeHelpText" class="dim">
          Drag &amp; drop <code>.blend</code> files -&gt; click <strong>Send to Drive &amp; Open Colab</strong> -&gt; click <strong>Play (▶)</strong> in Colab.
        </span>
        <label class="check-label" title="Moves temp Bridge files to your target folder when done and deletes temp Bridge files so nothing is duplicated">
          <input type="checkbox" id="bridgeAutoMirror" checked onchange="saveBridgeToggle()" /> Auto-move output to target folder &amp; clean Bridge when done (no duplicates)
        </label>
      </div>

      <div id="bridgeSyncBox" class="sync-box hidden"></div>

      <details style="margin-top:8px;">
        <summary class="dim" style="cursor:pointer;">Manual Mode (for PCs without Google Drive Desktop)</summary>
        <div style="margin-top:8px;">
          <div class="row" style="margin-bottom:8px;">
            <button class="btn btn-sm" type="button" onclick="prepColab(true)">Copy 1-Line Code</button>
            <button class="btn btn-sm" type="button" onclick="downloadColabNotebook()">Download .ipynb</button>
          </div>
          <div id="colabWarn" class="notice notice-warn hidden" style="margin-bottom:6px;"></div>
          <div id="colabQuickWrap" class="quick-box hidden">
            <span id="colabQuickCode" class="quick-code"></span>
            <button id="btnCopyQuick" class="btn btn-sm btn-primary" type="button" onclick="copyQuickCode()">Copy</button>
          </div>
          <details style="margin-top:6px;">
            <summary class="dim" style="cursor:pointer;">Show Colab Parameters</summary>
            <pre id="colabFields" class="console" style="margin-top:6px; min-height:60px;"></pre>
          </details>
        </div>
      </details>
    </div>
  </div>

  <!-- Bottom Split: Status & Log + Live Preview -->
  <div class="split">
    <div class="panel">
      <div class="panel-head">
        <div class="row">
          <span class="panel-title">Status &amp; Log</span>
          <span id="statusText" class="chip num">IDLE</span>
        </div>
        <a class="btn btn-xs" href="/api/logs.txt">Download Log</a>
      </div>
      <div class="panel-body">
        <div class="hud-grid num">
          <div class="hud-cell"><div class="hud-k">Progress</div><div id="hudPct" class="hud-v">0%</div></div>
          <div class="hud-cell"><div class="hud-k">Frames</div><div id="hudFrames" class="hud-v">0 / 0</div></div>
          <div class="hud-cell"><div class="hud-k">Last</div><div id="hudLast" class="hud-v">-</div></div>
          <div class="hud-cell"><div class="hud-k">ETA</div><div id="hudEta" class="hud-v">-</div></div>
        </div>
        <div class="progress-track"><div id="progressFill" class="progress-fill"></div></div>
        <div id="progressMeta" class="muted" style="margin-bottom:6px;">Ready.</div>
        <pre id="logBox" class="console">(No render logs yet)</pre>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">Live Preview</span>
        <span id="previewMeta" class="muted">-</span>
      </div>
      <div class="panel-body">
        <div class="preview-box">
          <img id="previewImg" class="hidden" alt="Render Preview" />
          <span id="previewEmpty" class="muted">No preview image yet</span>
        </div>
      </div>
    </div>
  </div>

  <!-- Drawer: Telegram / Discord Notifier -->
  <details id="drawerNotifier" class="drawer">
    <summary>
      <span>Mobile Notifications &amp; Remote Control (Telegram Bot + Discord Webhook)</span>
      <span class="muted">Optional</span>
    </summary>
    <div class="drawer-body">
      <p class="dim" style="margin:0 0 10px 0;">
        Monitor &amp; control renders from your phone via Telegram (<code>/status</code>, <code>/preview</code>, <code>/pause</code>, <code>/resume</code>, <code>/stop</code>). Saved locally on this PC only (<code>~/.blender-render-studio/notifier.json</code>).
      </p>
      <div class="grid3">
        <div><label class="field-label">Telegram Bot Token</label><input id="tgToken" placeholder="123456:ABC..." /></div>
        <div><label class="field-label">Telegram Chat ID</label><input id="tgChatId" placeholder="987654321" /></div>
        <div><label class="field-label">Discord Webhook URL</label><input id="dcHook" placeholder="https://discord.com/api/webhooks/..." /></div>
      </div>
      <div class="row" style="margin-top:10px;">
        <button class="btn btn-sm btn-primary" type="button" onclick="saveNotifier()">Save Settings</button>
        <button class="btn btn-sm" type="button" onclick="testNotifier()">Send Test</button>
      </div>
    </div>
  </details>

  <!-- Drawer: History -->
  <details id="drawerHistory" class="drawer" ontoggle="if(this.open) loadHistory()">
    <summary>
      <span>Render History</span>
      <span class="muted">Last 50 renders</span>
    </summary>
    <div id="historyBox" class="drawer-body dim">Click to load history...</div>
  </details>
</div>

<input type="file" id="jsonFileInput" accept=".json" class="hidden" onchange="handleJsonUpload(event)" />

<script>
const PREFS_KEY = 'brs_ui_prefs_v21';
let uiMode = 'local';
let jobs = [];
let pollTimer = null;
let bridgePollTimer = null;
let lastPreviewTs = 0;
let lastState = 'IDLE';
let bridgeState = { active: false, bridgeDir: '', roots: [], jobs: [] };

function makeJob(partial = {}) {
  return {
    enabled: partial.enabled !== undefined ? partial.enabled : true,
    label: partial.label || '',
    input: partial.input || '',
    output: partial.output || '',
    preset: partial.preset || 'opsi_a_studio',
    camera_mode: partial.camera_mode || 'auto',
    frames: partial.frames || '',
    resolution_scale: partial.resolution_scale || '',
    custom_samples: partial.custom_samples || '',
    scene_name: partial.scene_name || '',
    max_crash_retries: partial.max_crash_retries !== undefined ? partial.max_crash_retries : 2,
    path_status: null,
    _advOpen: Boolean(partial._advOpen || false),
  };
}

function saveUiPrefs() {
  try {
    const cleanJobs = jobs.map(({ path_status, _advOpen, ...rest }) => rest);
    const data = {
      uiMode,
      guardEnabled: document.getElementById('guardEnabled').checked,
      allowCpu: document.getElementById('allowCpu').checked,
      chimeEnabled: document.getElementById('chimeEnabled').checked,
      postAction: document.getElementById('postAction').value,
      onErrorPolicy: document.getElementById('onErrorPolicy').value,
      jobsDraft: cleanJobs,
    };
    localStorage.setItem(PREFS_KEY, JSON.stringify(data));
  } catch (e) {}
}

function loadUiPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    if (p && typeof p === 'object') {
      if (p.guardEnabled !== undefined) document.getElementById('guardEnabled').checked = Boolean(p.guardEnabled);
      if (p.allowCpu !== undefined) document.getElementById('allowCpu').checked = Boolean(p.allowCpu);
      if (p.chimeEnabled !== undefined) document.getElementById('chimeEnabled').checked = Boolean(p.chimeEnabled);
      if (p.postAction) document.getElementById('postAction').value = p.postAction;
      if (p.onErrorPolicy) document.getElementById('onErrorPolicy').value = p.onErrorPolicy;
      if (p.uiMode === 'colab' || p.uiMode === 'local') uiMode = p.uiMode;
      return p;
    }
  } catch (e) {}
  return null;
}

function setMode(mode) {
  uiMode = mode === 'colab' ? 'colab' : 'local';
  document.getElementById('tabLocal').classList.toggle('active', uiMode === 'local');
  document.getElementById('tabColab').classList.toggle('active', uiMode === 'colab');
  document.getElementById('pcActions').classList.toggle('hidden', uiMode !== 'local');
  document.getElementById('colabActions').classList.toggle('hidden', uiMode !== 'colab');
  document.getElementById('postActionWrap').classList.toggle('hidden', uiMode !== 'local');
  document.getElementById('colabBox').classList.toggle('hidden', uiMode !== 'colab');
  if (uiMode === 'colab') {
    loadBridgeStatus();
    if (!bridgePollTimer) bridgePollTimer = setInterval(loadBridgeStatus, 5000);
  } else if (bridgePollTimer) {
    clearInterval(bridgePollTimer);
    bridgePollTimer = null;
  }
  saveUiPrefs();
  renderJobs();
  updateJobLiveSlots();
}

function closeMenus() {
  document.querySelectorAll('.dropdown-menu, .popover-card').forEach(el => el.classList.add('hidden'));
}

function toggleMenu(id, ev) {
  if (ev) ev.stopPropagation();
  const target = document.getElementById(id);
  const wasHidden = target.classList.contains('hidden');
  closeMenus();
  if (wasHidden) target.classList.remove('hidden');
}

document.addEventListener('click', closeMenus);

function toggleDrawer(id) {
  const el = document.getElementById(id);
  el.open = !el.open;
  if (el.open) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function addEmptyJob(partial = {}) {
  jobs.push(makeJob(partial));
  renderJobs();
  validatePaths();
  saveUiPrefs();
}

function duplicateJob(idx) {
  const copy = JSON.parse(JSON.stringify(jobs[idx]));
  jobs.splice(idx + 1, 0, makeJob(copy));
  renderJobs();
  validatePaths();
  saveUiPrefs();
}

function moveJob(idx, dir) {
  const n = idx + dir;
  if (n < 0 || n >= jobs.length) return;
  [jobs[idx], jobs[n]] = [jobs[n], jobs[idx]];
  renderJobs();
  saveUiPrefs();
}

function removeJob(idx) {
  jobs.splice(idx, 1);
  if (jobs.length === 0) jobs.push(makeJob());
  renderJobs();
  validatePaths();
  saveUiPrefs();
}

function toggleAdv(idx) {
  jobs[idx]._advOpen = !jobs[idx]._advOpen;
  renderJobs();
}

function advSummaryText(j) {
  const parts = [];
  if (j.camera_mode && j.camera_mode !== 'auto') parts.push(j.camera_mode === 'active_only' ? 'Active Camera' : 'All Cameras');
  if (j.frames) parts.push('f ' + j.frames);
  if (j.resolution_scale && String(j.resolution_scale) !== '100') parts.push(j.resolution_scale + '%');
  if (j.custom_samples) parts.push(j.custom_samples + ' samp');
  if (j.scene_name) parts.push('Scene: ' + j.scene_name);
  if (Number(j.max_crash_retries) !== 2) parts.push('Retries ' + j.max_crash_retries);
  return parts.join(' • ');
}

function updateSummary() {
  const active = jobs.filter(j => j.enabled).length;
  document.getElementById('queueSummary').textContent = `${active} active of ${jobs.length} jobs`;
}

function escHtml(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function renderJobs() {
  const box = document.getElementById('jobsList');
  box.innerHTML = '';
  const inPlaceholder = uiMode === 'colab'
    ? 'https://drive.google.com/file/d/... or UPLOAD_LOKAL'
    : 'C:\\Project\\scene.blend or G:\\My Drive\\scene.blend';
  const outPlaceholder = uiMode === 'colab'
    ? 'https://drive.google.com/drive/folders/... or G:\\My Drive\\Output'
    : 'C:\\Output\\Render or G:\\My Drive\\Output';

  jobs.forEach((j, idx) => {
    const div = document.createElement('div');
    div.className = 'job-row' + (j.enabled ? '' : ' disabled');
    const st = j.path_status;
    const dotClass = st ? (st.ok ? 'dot dot-ok' : 'dot dot-bad') : 'dot';
    const statusTxt = st ? st.message : 'Missing path';
    const advSum = advSummaryText(j);

    div.innerHTML = `
      <div class="job-head">
        <div class="row">
          <input type="checkbox" ${j.enabled ? 'checked' : ''} onchange="jobs[${idx}].enabled=this.checked;updateSummary();saveUiPrefs();renderJobs();" />
          <span class="job-idx num">#${idx + 1}</span>
          <input class="job-label-input" value="${escHtml(j.label)}" placeholder="Job label (optional)" oninput="jobs[${idx}].label=this.value;saveUiPrefs();" />
          <span class="status-dot"><span class="${dotClass}"></span>${escHtml(statusTxt)}</span>
        </div>
        <div class="row">
          <button class="btn btn-xs btn-ghost" type="button" title="Move Up" onclick="moveJob(${idx}, -1)">▲</button>
          <button class="btn btn-xs btn-ghost" type="button" title="Move Down" onclick="moveJob(${idx}, 1)">▼</button>
          <button class="btn btn-xs btn-ghost" type="button" title="Duplicate" onclick="duplicateJob(${idx})">Duplicate</button>
          <button class="btn btn-xs btn-ghost" type="button" title="Remove" style="color:#d47b7b;" onclick="removeJob(${idx})">Remove</button>
        </div>
      </div>

      <div class="grid2">
        <div>
          <label class="field-label">Blend File</label>
          <div class="row nowrap">
            <input value="${escHtml(j.input)}" placeholder="${escHtml(inPlaceholder)}" oninput="jobs[${idx}].input=this.value;saveUiPrefs();" onblur="validatePaths()" />
            <button class="btn btn-sm" type="button" onclick="pickJobFile(${idx})">Browse</button>
          </div>
        </div>
        <div>
          <label class="field-label">Output Folder</label>
          <div class="row nowrap">
            <input value="${escHtml(j.output)}" placeholder="${escHtml(outPlaceholder)}" oninput="jobs[${idx}].output=this.value;saveUiPrefs();" onblur="validatePaths()" />
            <button class="btn btn-sm" type="button" onclick="pickJobFolder(${idx})">Browse</button>
            <button class="btn btn-sm" type="button" title="Open local folder in File Explorer" onclick="openOutputFolder(${idx})">Open</button>
            <span class="bridge-live-slot" data-job-idx="${idx}"></span>
          </div>
        </div>
      </div>

      <div class="job-subbar">
        <div class="row nowrap" style="min-width:250px;">
          <span class="dim" style="white-space:nowrap;">Preset:</span>
          <select style="width:auto;" onchange="jobs[${idx}].preset=this.value;saveUiPrefs();">
            <option value="opsi_a_studio" ${j.preset==='opsi_a_studio'?'selected':''}>Studio 16-bit (128 samp, AgX)</option>
            <option value="draft_fast" ${j.preset==='draft_fast'?'selected':''}>Fast Draft (48 samp, 8-bit)</option>
            <option value="ultra_final" ${j.preset==='ultra_final'?'selected':''}>Ultra Final (256 samp, 16-bit)</option>
            <option value="preserve_blend" ${j.preset==='preserve_blend'?'selected':''}>Use .blend File Settings</option>
          </select>
        </div>
        <div class="row">
          ${advSum ? `<span class="adv-summary">${escHtml(advSum)}</span>` : ''}
          <button class="btn btn-xs btn-ghost" type="button" onclick="toggleAdv(${idx})">
            Advanced ${j._advOpen ? '▾' : '▸'}
          </button>
        </div>
      </div>

      <div class="grid-adv ${j._advOpen ? '' : 'hidden'}">
        <div>
          <label class="field-label">Camera</label>
          <select onchange="jobs[${idx}].camera_mode=this.value;saveUiPrefs();renderJobs();">
            <option value="auto" ${j.camera_mode==='auto'?'selected':''}>Auto Camera</option>
            <option value="active_only" ${j.camera_mode==='active_only'?'selected':''}>Active Camera</option>
            <option value="all_cameras" ${j.camera_mode==='all_cameras'?'selected':''}>All Cameras</option>
          </select>
        </div>
        <div>
          <label class="field-label">Frame Range</label>
          <input value="${escHtml(j.frames)}" placeholder="1..120 (empty=all)" oninput="jobs[${idx}].frames=this.value;saveUiPrefs();" />
        </div>
        <div>
          <label class="field-label">Scale %</label>
          <input value="${escHtml(String(j.resolution_scale||''))}" placeholder="100" oninput="jobs[${idx}].resolution_scale=this.value;saveUiPrefs();" />
        </div>
        <div>
          <label class="field-label">Samples</label>
          <input value="${escHtml(String(j.custom_samples||''))}" placeholder="Auto" oninput="jobs[${idx}].custom_samples=this.value;saveUiPrefs();" />
        </div>
        <div>
          <label class="field-label">Scene Name</label>
          <input value="${escHtml(j.scene_name||'')}" placeholder="Default" oninput="jobs[${idx}].scene_name=this.value;saveUiPrefs();" />
        </div>
        <div>
          <label class="field-label">Max Retries</label>
          <input value="${escHtml(String(j.max_crash_retries ?? 2))}" placeholder="2" oninput="jobs[${idx}].max_crash_retries=this.value;saveUiPrefs();" />
        </div>
      </div>
    `;
    box.appendChild(div);
  });
  updateSummary();
  updateJobLiveSlots();
}

async function pickJobFile(idx) {
  const res = await fetch('/api/pick-file', { method: 'POST' });
  const d = await res.json();
  if (d.path) {
    jobs[idx].input = d.path;
    if (!(jobs[idx].output || '').trim()) {
      const sep = d.path.includes('\\') ? '\\' : '/';
      const cut = d.path.lastIndexOf(sep);
      if (cut > 0) {
        const dir = d.path.slice(0, cut);
        const base = d.path.slice(cut + 1).replace(/\.blend$/i, '');
        if (base) jobs[idx].output = dir + sep + 'RENDER_' + base;
      }
    }
    saveUiPrefs();
    renderJobs();
    validatePaths();
  }
}

async function pickJobFolder(idx) {
  const res = await fetch('/api/pick-folder', { method: 'POST' });
  const d = await res.json();
  if (d.path) {
    jobs[idx].output = d.path;
    saveUiPrefs();
    renderJobs();
    validatePaths();
  }
}

async function openOutputFolder(idx) {
  const p = (jobs[idx] && jobs[idx].output) ? jobs[idx].output.trim() : '';
  if (!p) { alert('Enter an output folder first.'); return; }
  const res = await fetch('/api/open-folder', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: p })
  });
  if (!res.ok) {
    const d = await res.json();
    alert(d.error || 'Local folder does not exist yet.');
  }
}

async function importFolderBlends() {
  const res = await fetch('/api/scan-folder', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder: '' })
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Failed to read folder'); return; }
  if (!d.files || d.files.length === 0) { alert('No .blend files found in that folder.'); return; }
  const outRoot = prompt('Enter the main output folder for all files in this folder (local path or Drive folder link):', d.folder + '\\RENDERED');
  if (!outRoot) return;
  if (jobs.length === 1 && !jobs[0].input && !jobs[0].output) jobs = [];
  for (const fp of d.files) {
    const base = fp.split(/[\\/]/).pop().replace(/\.blend$/i, '');
    const out = outRoot.includes('drive.google.com') ? outRoot : (outRoot.replace(/[\\/]+$/, '') + '\\' + base);
    jobs.push(makeJob({ label: base, input: fp, output: out }));
  }
  saveUiPrefs();
  renderJobs();
  validatePaths();
}

async function validatePaths() {
  const res = await fetch('/api/validate-jobs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ jobs })
  });
  if (!res.ok) return;
  const d = await res.json();
  (d.results || []).forEach((st, idx) => { if (jobs[idx]) jobs[idx].path_status = st; });
  renderJobs();
}

function buildPayload() {
  const guard = document.getElementById('guardEnabled').checked;
  const cpu = document.getElementById('allowCpu').checked;
  const onErr = document.getElementById('onErrorPolicy').value;
  return {
    post_action: document.getElementById('postAction').value,
    jobs: jobs.map((j, idx) => ({
      ...j,
      tag: 'P' + (idx + 1),
      guard_enabled: guard,
      allow_cpu: cpu,
      on_job_error: onErr,
    })),
  };
}

function buildColabRequestBody() {
  const active = jobs.filter(j => j.enabled);
  const first = active[0] || jobs[0] || {};
  const guard = document.getElementById('guardEnabled').checked;
  const onErr = document.getElementById('onErrorPolicy').value;
  const base = {
    preset: first.preset || 'opsi_a_studio',
    camera_mode: first.camera_mode || 'auto',
    frame_range: first.frames || '',
    resolution_scale: first.resolution_scale || null,
    custom_samples: first.custom_samples || null,
    scene_name: first.scene_name || '',
    max_crash_retries: first.max_crash_retries !== undefined ? first.max_crash_retries : 2,
    on_job_error: onErr,
    safety_guard: guard,
  };
  if (active.length > 1) {
    return {
      ...base,
      queue_mode: true,
      queue_text: active.map(j => `${j.label || 'Job'} :: ${j.input} => ${j.output}`).join('\n'),
    };
  }
  return {
    ...base,
    queue_mode: false,
    input: first.input || '',
    output: first.output || '',
    label: first.label || '',
  };
}

async function prepColab(autoCopy = false) {
  const active = jobs.filter(j => j.enabled);
  if (!active.length || active.some(j => !j.input.trim() || !j.output.trim())) {
    alert('Fill in both Blend File and Output Folder on at least 1 active job first.');
    return null;
  }
  const res = await fetch('/api/colab-config', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(buildColabRequestBody())
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Invalid input'); return null; }

  document.getElementById('colabBox').classList.remove('hidden');
  document.getElementById('colabOpenLink').href = d.colab_url;
  document.getElementById('colabDirectLink').href = d.colab_url;

  const cw = document.getElementById('colabWarn');
  if (d.warnings && d.warnings.length) {
    cw.textContent = d.warnings.join(' | ');
    cw.classList.remove('hidden');
  } else {
    cw.classList.add('hidden');
  }

  if (d.QUICK_CONFIG) {
    document.getElementById('colabQuickCode').textContent = d.QUICK_CONFIG;
    document.getElementById('colabQuickWrap').classList.remove('hidden');
  }

  const lines = [
    'QUICK_CONFIG     = ' + (d.QUICK_CONFIG || ''),
    'INPUT_BLEND      = ' + d.INPUT_BLEND,
    'OUTPUT_FOLDER    = ' + d.OUTPUT_FOLDER,
    'JOB_LABEL        = ' + d.JOB_LABEL,
    'QUALITY_PRESET   = ' + d.QUALITY_PRESET,
    'CAMERA_MODE      = ' + d.CAMERA_MODE,
    'FRAME_RANGE      = ' + d.FRAME_RANGE,
    'RESOLUTION_SCALE = ' + d.RESOLUTION_SCALE,
    'CUSTOM_SAMPLES   = ' + d.CUSTOM_SAMPLES,
    'SCENE_NAME       = ' + d.SCENE_NAME,
  ];
  if (d.MULTI_JOB_QUEUE) lines.push('MULTI_JOB_QUEUE  =\n' + d.MULTI_JOB_QUEUE);
  document.getElementById('colabFields').textContent = lines.join('\n');

  if (autoCopy && d.QUICK_CONFIG) {
    await copyQuickCode(d.QUICK_CONFIG);
  }
  return d;
}

async function copyQuickCode(explicitText) {
  const txt = explicitText || document.getElementById('colabQuickCode').textContent || '';
  if (!txt) return;
  try {
    await navigator.clipboard.writeText(txt);
    const btn = document.getElementById('btnCopyQuick');
    btn.textContent = 'Copied ✓';
    setTimeout(() => { btn.textContent = 'Copy'; }, 1800);
  } catch (e) {
    prompt('Copy the QUICK_CONFIG code below:', txt);
  }
}

async function downloadColabNotebook() {
  const active = jobs.filter(j => j.enabled);
  if (!active.length || active.some(j => !j.input.trim() || !j.output.trim())) {
    alert('Fill in both Blend File and Output Folder on at least 1 active job first.');
    return;
  }
  const res = await fetch('/api/colab-notebook', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(buildColabRequestBody())
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Failed to generate .ipynb'); return; }
  const blob = new Blob([d.content], { type: 'application/x-ipynb+json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = d.filename || 'Blender_Render_Studio.ipynb';
  a.click();
  await prepColab(false);
}

async function startLocal() {
  const res = await fetch('/api/start-local', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(buildPayload())
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Failed to start render'); return; }
  pollStatus();
}

async function pauseLocal() { await fetch('/api/pause', { method: 'POST' }); pollStatus(); }
async function resumeLocal() { await fetch('/api/resume', { method: 'POST' }); pollStatus(); }
async function stopLocal() { await fetch('/api/stop', { method: 'POST' }); pollStatus(); }

function saveJsonFile() {
  const clean = jobs.map(({ path_status, _advOpen, ...rest }) => rest);
  const blob = new Blob([JSON.stringify(clean, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'render_queue.json';
  a.click();
}

function loadJsonFile() { document.getElementById('jsonFileInput').click(); }

function handleJsonUpload(ev) {
  const f = ev.target.files[0];
  if (!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    try {
      const arr = JSON.parse(rd.result);
      if (Array.isArray(arr) && arr.length) {
        jobs = arr.map(x => makeJob(x));
        saveUiPrefs();
        renderJobs();
        validatePaths();
      }
    } catch (e) { alert('Invalid JSON file: ' + e); }
  };
  rd.readAsText(f);
}

async function exportBatchScript(shell) {
  const res = await fetch('/api/export-script', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...buildPayload(), shell })
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Failed to export script'); return; }
  const blob = new Blob([d.content], { type: 'text/plain' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = d.filename;
  a.click();
}

function playChime() {
  if (!document.getElementById('chimeEnabled').checked) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [523.25, 659.25, 783.99].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.frequency.value = freq;
      osc.type = 'sine';
      g.gain.setValueAtTime(0.08, ctx.currentTime + i * 0.12);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.12 + 0.35);
      osc.connect(g); g.connect(ctx.destination);
      osc.start(ctx.currentTime + i * 0.12);
      osc.stop(ctx.currentTime + i * 0.12 + 0.36);
    });
  } catch (e) {}
}

async function pollStatus() {
  const res = await fetch('/api/status');
  if (!res.ok) return;
  const s = await res.json();
  if (lastState === 'RUNNING' && s.state === 'DONE') playChime();
  lastState = s.state;

  document.getElementById('statusText').textContent = s.paused ? 'PAUSED' : s.state;
  document.getElementById('btnLocal').disabled = s.running;
  document.getElementById('btnStop').classList.toggle('hidden', !s.running);
  document.getElementById('btnPause').classList.toggle('hidden', !s.running || s.paused);
  document.getElementById('btnResume').classList.toggle('hidden', !s.running || !s.paused);

  const pct = s.total_frames > 0 ? Math.min(100, Math.round(100 * s.done_frames / s.total_frames)) : 0;
  document.getElementById('hudPct').textContent = pct + '%';
  document.getElementById('hudFrames').textContent = `${s.done_frames} / ${s.total_frames}`;
  document.getElementById('hudLast').textContent = s.last_sec > 0 ? `${s.last_sec.toFixed(1)}s` : '-';
  document.getElementById('hudEta').textContent = s.eta_min > 0 ? `${s.eta_min.toFixed(1)}m` : '-';
  document.getElementById('progressFill').style.width = pct + '%';
  document.getElementById('progressMeta').textContent = s.running || s.done_frames > 0
    ? `Active job: ${s.current_job || '-'}`
    : (s.last_error || 'Ready.');

  const lb = document.getElementById('logBox');
  lb.textContent = (s.logs && s.logs.length) ? s.logs.join('\n') : '(No render logs yet)';
  lb.scrollTop = lb.scrollHeight;

  if (s.has_preview && s.preview_ts !== lastPreviewTs) {
    lastPreviewTs = s.preview_ts;
    const img = document.getElementById('previewImg');
    img.src = '/api/preview-latest?t=' + s.preview_ts;
    img.classList.remove('hidden');
    document.getElementById('previewEmpty').classList.add('hidden');
    document.getElementById('previewMeta').textContent = s.preview_label || 'Latest';
  }

  if (s.pending_external_count > 0) {
    const cr = await fetch('/api/queue/consume-external', { method: 'POST' });
    const cd = await cr.json();
    if (cd.items && cd.items.length) {
      if (jobs.length === 1 && !jobs[0].input && !jobs[0].output) jobs = [];
      cd.items.forEach(item => jobs.push(makeJob(item)));
      saveUiPrefs();
      renderJobs();
      validatePaths();
    }
  }

  if (s.running && !pollTimer) {
    pollTimer = setInterval(pollStatus, 1500);
  } else if (!s.running && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function loadDoctorAndHw() {
  const [dr, hr] = await Promise.all([fetch('/api/doctor'), fetch('/api/hardware')]);
  if (dr.ok) {
    const d = await dr.json();
    const bl = (d.blenders && d.blenders.length) ? ('Blender ' + d.blenders[0].version) : 'No Blender';
    document.getElementById('envBadge').textContent = `${d.gpu.gpu_name} | ${bl} | ${d.ffmpeg ? 'FFmpeg OK' : 'No FFmpeg'}`;
    if (d.notes && d.notes.length) {
      document.getElementById('envWarnText').textContent = d.notes.join(' ');
      document.getElementById('envWarn').classList.remove('hidden');
    }
  }
  if (hr.ok) {
    const h = await hr.json();
    const gTxt = h.has_gpu ? `GPU ${h.gpu_util_pct ?? '-'}% (${h.vram_used_mib ?? '-'}/${h.vram_total_mib ?? '-'} MB)` : 'No GPU';
    const rTxt = h.ram_total_gb ? `RAM ${h.ram_used_gb}/${h.ram_total_gb} GB` : '';
    document.getElementById('hwBadge').textContent = `${gTxt}${rTxt ? ' | ' + rTxt : ''}`;
  }
}

async function checkSession() {
  const res = await fetch('/api/session');
  if (!res.ok) return;
  const d = await res.json();
  if (d.session && d.session.jobs && d.session.jobs.length) {
    window._savedSession = d.session;
    document.getElementById('recoveryText').textContent =
      `Interrupted session found (${d.session.status}, ${d.session.updated_at}) with ${d.session.jobs.length} job(s). Completed frames will be skipped automatically.`;
    document.getElementById('recoveryBanner').classList.remove('hidden');
  }
}

function restoreSession() {
  if (!window._savedSession) return;
  jobs = window._savedSession.jobs.map(x => makeJob(x));
  saveUiPrefs();
  renderJobs();
  validatePaths();
  document.getElementById('recoveryBanner').classList.add('hidden');
}

async function dismissSession() {
  await fetch('/api/session/clear', { method: 'POST' });
  document.getElementById('recoveryBanner').classList.add('hidden');
}

async function loadNotifier() {
  const res = await fetch('/api/notifier');
  if (!res.ok) return;
  const d = await res.json();
  document.getElementById('tgToken').value = d.telegram_token || '';
  document.getElementById('tgChatId').value = d.telegram_chat_id || '';
  document.getElementById('dcHook').value = d.discord_webhook || '';
}

async function saveNotifier() {
  const res = await fetch('/api/notifier', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      telegram_token: document.getElementById('tgToken').value,
      telegram_chat_id: document.getElementById('tgChatId').value,
      discord_webhook: document.getElementById('dcHook').value,
    })
  });
  alert(res.ok ? 'Notification settings saved!' : 'Failed to save.');
}

async function testNotifier() {
  await saveNotifier();
  const res = await fetch('/api/test-notify', { method: 'POST' });
  const d = await res.json();
  alert(res.ok ? (d.message || 'Test message sent!') : (d.error || 'Failed to send.'));
}

async function loadHistory() {
  const res = await fetch('/api/history');
  if (!res.ok) return;
  const d = await res.json();
  const rows = d.history || [];
  const box = document.getElementById('historyBox');
  if (!rows.length) { box.textContent = 'No render history yet.'; return; }
  box.innerHTML = '<table><tr><th>Time</th><th>Label</th><th>Status</th><th>Frames</th><th>Duration</th><th>Output</th></tr>' +
    rows.slice(0, 20).map(r => `<tr><td>${escHtml(r.timestamp)}</td><td>${escHtml(r.label)}</td><td>${escHtml(r.status)}</td><td class="num">${r.frames_ok}/${r.frames_expected}</td><td class="num">${Math.round((r.elapsed_sec||0)/60*10)/10}m</td><td>${escHtml(r.output)}</td></tr>`).join('') +
    '</table>';
}

async function installBlenderAddon() {
  const res = await fetch('/api/install-addon', { method: 'POST', body: '{}' });
  const d = await res.json();
  alert(res.ok ? (d.message || 'Add-on installed!') : (d.error || 'Failed to install add-on.'));
}

function addPathsToQueue(paths) {
  if (!Array.isArray(paths) || !paths.length) return;
  const blendFiles = paths.filter(p => String(p).toLowerCase().endsWith('.blend'));
  if (!blendFiles.length) return;
  if (jobs.length === 1 && !jobs[0].input && !jobs[0].output) jobs = [];
  for (const p of blendFiles) {
    const sep = p.includes('\\') ? '\\' : '/';
    const cut = p.lastIndexOf(sep);
    const dir = cut > 0 ? p.slice(0, cut) : '';
    const base = p.slice(cut + 1).replace(/\.blend$/i, '');
    const autoOut = (dir && base) ? (dir + sep + 'RENDER_' + base) : '';
    jobs.push(makeJob({ label: base, input: p, output: autoOut }));
  }
  saveUiPrefs();
  renderJobs();
  validatePaths();
}

window.__onNativeDrop = function(paths) {
  document.getElementById('dropOverlay').classList.add('hidden');
  addPathsToQueue(paths);
};

(function setupDragOverlay() {
  let dragDepth = 0;
  document.addEventListener('dragenter', (e) => {
    e.preventDefault();
    dragDepth++;
    document.getElementById('dropOverlay').classList.remove('hidden');
  });
  document.addEventListener('dragover', (e) => { e.preventDefault(); });
  document.addEventListener('dragleave', (e) => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) document.getElementById('dropOverlay').classList.add('hidden');
  });
  document.addEventListener('drop', (e) => {
    e.preventDefault();
    dragDepth = 0;
    document.getElementById('dropOverlay').classList.add('hidden');
  });
})();

function _normPathKey(p) {
  return String(p || '').trim().replace(/[\\/]+$/, '').toLowerCase();
}

function _findBridgeJobIndex(j) {
  const bjList = bridgeState.jobs || [];
  if (!bjList.length) return -1;
  const outKey = _normPathKey(j.output);
  if (outKey) {
    const byOut = bjList.findIndex(b => _normPathKey(b.local_mirror_dir) === outKey || _normPathKey(b.output_dir) === outKey);
    if (byOut >= 0) return byOut;
  }
  const lbl = String(j.label || '').trim().toLowerCase().replace(/[^a-z0-9._-]+/g, '_');
  if (lbl) {
    const byLbl = bjList.findIndex(b => String(b.label || '').toLowerCase() === lbl);
    if (byLbl >= 0) return byLbl;
  }
  if (jobs.length === 1 && bjList.length === 1) return 0;
  return -1;
}

function updateJobLiveSlots() {
  document.querySelectorAll('.bridge-live-slot').forEach(slot => {
    const idx = Number(slot.getAttribute('data-job-idx'));
    const j = jobs[idx];
    if (uiMode !== 'colab' || !j) {
      slot.innerHTML = '';
      return;
    }
    const bjIdx = _findBridgeJobIndex(j);
    const bj = bjIdx >= 0 ? bridgeState.jobs[bjIdx] : null;
    if (bj && (bj.live_frames_dir || bj.output_dir)) {
      slot.innerHTML = `<button class="btn btn-sm btn-primary" type="button" title="Open live frames folder in File Explorer" onclick="openBridgeJobFolder(${bjIdx}, 'live')">Live Output</button>`;
    } else {
      slot.innerHTML = '';
    }
  });
}

async function openBridgeJobFolder(bridgeJobIdx, kind) {
  const j = (bridgeState.jobs || [])[bridgeJobIdx];
  if (!j) return;
  const p = (kind === 'target')
    ? (j.local_mirror_dir || j.output_dir || '')
    : (j.live_frames_dir || j.output_dir || '');
  if (!p) { alert('Output folder is not ready yet.'); return; }
  const res = await fetch('/api/open-folder', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: p })
  });
  if (!res.ok) {
    const d = await res.json();
    alert(d.error || 'Output folder does not exist yet.');
  }
}

async function loadBridgeStatus() {
  try {
    const res = await fetch('/api/bridge/status');
    if (!res.ok) return;
    const d = await res.json();
    bridgeState.active = Boolean(d.bridge_active);
    bridgeState.bridgeDir = d.bridge_dir || '';
    bridgeState.roots = d.detected_roots || [];
    const prog = d.progress || {};
    bridgeState.jobs = prog.jobs || [];

    const sel = document.getElementById('bridgeRootSelect');
    const prevVal = sel.value;
    sel.innerHTML = '';
    const opts = [];
    bridgeState.roots.forEach(r => {
      opts.push({ value: r.bridge_path, label: `${r.drive} (${r.bridge_path})${r.bridge_exists ? ' [Ready]' : ''}` });
    });
    if (bridgeState.bridgeDir && !opts.some(o => o.value.toLowerCase() === bridgeState.bridgeDir.toLowerCase())) {
      opts.unshift({ value: bridgeState.bridgeDir, label: bridgeState.bridgeDir });
    }
    if (!opts.length) {
      opts.push({ value: '', label: '-- Google Drive Desktop not detected (click Browse) --' });
    }
    opts.forEach(o => {
      const opt = document.createElement('option');
      opt.value = o.value;
      opt.textContent = o.label;
      sel.appendChild(opt);
    });
    if (bridgeState.bridgeDir) sel.value = bridgeState.bridgeDir;
    else if (prevVal && opts.some(o => o.value === prevVal)) sel.value = prevVal;

    document.getElementById('bridgeAutoMirror').checked = Boolean(d.settings && d.settings.auto_mirror_to_local);
    const badge = document.getElementById('bridgeStatusBadge');
    if (bridgeState.active) {
      badge.innerHTML = `<span class="dot dot-ok"></span>Active: ${escHtml(bridgeState.bridgeDir)}`;
    } else if (bridgeState.roots.length) {
      badge.innerHTML = `<span class="dot dot-bad"></span>Drive found — click Enable Bridge`;
    } else {
      badge.innerHTML = `<span class="dot dot-bad"></span>Drive Desktop folder not selected`;
    }

    const syncBox = document.getElementById('bridgeSyncBox');
    if (prog.has_active_queue && Array.isArray(prog.jobs) && prog.jobs.length) {
      const lines = prog.jobs.map((j, idx) => {
        const tot = j.frames_expected > 0 ? j.frames_expected : '?';
        const vids = (j.videos_synced && j.videos_synced.length) ? escHtml(j.videos_synced.join(', ')) : '';
        let stTxt = '';
        if (j.moved_to_target) {
          stTxt = 'Moved to target folder ✓ (Bridge cleaned)';
        } else if (j.all_complete && !j.in_bridge_temp) {
          stTxt = vids ? `Done ✓ (${vids})` : 'Done ✓';
        } else if (vids) {
          stTxt = `Video ready (${vids})`;
        } else if (j.in_bridge_temp && j.local_mirror_dir) {
          stTxt = 'Temp in Bridge — auto-moves to target folder when done';
        } else {
          stTxt = 'Direct in target folder (no duplicates)';
        }
        const liveBtn = (j.live_frames_dir || j.output_dir)
          ? `<button class="btn btn-xs btn-primary" type="button" onclick="openBridgeJobFolder(${idx}, 'live')">Open Live Output</button>`
          : '';
        return `<div class="sync-row"><div><strong>[${escHtml(j.tag)}] ${escHtml(j.label)}</strong>: <span class="num">${j.frames_synced}/${tot}</span> frames synced | ${stTxt}</div><div class="row">${liveBtn}</div></div>`;
      });
      syncBox.innerHTML = `<div class="dim" style="margin-bottom:4px;">Colab Live Sync (${escHtml(prog.created_at || '-')}):</div>` + lines.join('');
      syncBox.classList.remove('hidden');
      if (prog.latest_preview_path) pollStatus();
    } else {
      syncBox.classList.add('hidden');
    }
    updateJobLiveSlots();
  } catch (e) {}
}

async function activateBridge(customRoot) {
  const chosen = (customRoot !== undefined ? customRoot : document.getElementById('bridgeRootSelect').value).trim();
  if (!chosen) {
    alert('Select a Google Drive folder first using the dropdown or Browse.');
    return false;
  }
  const res = await fetch('/api/bridge/config', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      bridge_root: chosen,
      auto_mirror_to_local: document.getElementById('bridgeAutoMirror').checked,
    })
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Failed to enable Bridge'); return false; }
  await loadBridgeStatus();
  return true;
}

async function pickBridgeRoot() {
  const res = await fetch('/api/pick-folder', { method: 'POST' });
  const d = await res.json();
  if (d.path) await activateBridge(d.path);
}

async function onBridgeSelectChange() {
  const v = document.getElementById('bridgeRootSelect').value;
  if (v) await activateBridge(v);
}

async function saveBridgeToggle() {
  await fetch('/api/bridge/config', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      bridge_root: bridgeState.bridgeDir || document.getElementById('bridgeRootSelect').value || '',
      auto_mirror_to_local: document.getElementById('bridgeAutoMirror').checked,
    })
  });
  await loadBridgeStatus();
}

async function openBridgeFolder() {
  const p = bridgeState.bridgeDir || document.getElementById('bridgeRootSelect').value;
  if (!p) { alert('Bridge is not active yet.'); return; }
  const res = await fetch('/api/open-folder', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: p })
  });
  if (!res.ok) {
    const d = await res.json();
    alert(d.error || 'Bridge folder not found.');
  }
}

async function stageAndOpenColab() {
  const active = jobs.filter(j => j.enabled);
  if (!active.length || active.some(j => !j.input.trim())) {
    alert('Select a Blend File on at least 1 active job first.');
    return;
  }
  active.forEach(j => {
    if (!j.output.trim() && j.input.includes('\\')) {
      const cut = j.input.lastIndexOf('\\');
      const base = j.input.slice(cut + 1).replace(/\.blend$/i, '');
      j.output = j.input.slice(0, cut) + '\\RENDER_' + base;
    }
  });
  if (active.some(j => !j.output.trim())) {
    alert('Enter an Output Folder first.');
    return;
  }
  const bridgeRoot = (bridgeState.bridgeDir || document.getElementById('bridgeRootSelect').value || '').trim();
  if (!bridgeRoot) {
    alert('Select & enable a Drive Bridge folder first (or use Manual Mode below).');
    return;
  }
  const btn = document.getElementById('btnBridgeSend');
  const origTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Preparing Drive...';
  try {
    const res = await fetch('/api/bridge/stage-and-open', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...buildPayload(), bridge_root: bridgeRoot, open_browser: true })
    });
    const d = await res.json();
    if (!res.ok) { alert(d.error || 'Failed to send to Drive Bridge'); return; }
    document.getElementById('bridgeHelpText').innerHTML =
      `<strong>${d.staged_count} job(s) ready in Drive!</strong> Google Drive Desktop is syncing in the background — click <strong>Play (▶)</strong> in the newly opened Colab tab.`;
    await loadBridgeStatus();
  } finally {
    btn.disabled = false;
    btn.textContent = origTxt;
  }
}

let updatePollTimer = null;
let latestUpdateInfo = null;

async function checkForUpdate(manual = false) {
  try {
    const res = await fetch('/api/update/check');
    if (!res.ok) return;
    const d = await res.json();
    latestUpdateInfo = d;
    if (d.update_available) {
      document.getElementById('updateText').textContent = `New version v${d.latest_version} available (current: v${d.current_version})`;
      document.getElementById('updateReleaseLink').href = d.release_url || 'https://github.com/khallure/blender-render-studio/releases';
      document.getElementById('updateBanner').classList.remove('hidden');
    } else if (manual) {
      if (d.asset_pending) {
        alert(`Release v${d.latest_version} was just published and the installer is still building on GitHub. Try again in a few minutes.`);
      } else if (!d.ok && d.error) {
        alert(d.error);
      } else {
        alert(`You are already running the latest version (v${d.current_version}).`);
      }
    }
  } catch (e) {
    if (manual) alert('Failed to check for updates: ' + e);
  }
}

async function pollUpdateStatus() {
  try {
    const res = await fetch('/api/update/status');
    if (!res.ok) return;
    const s = await res.json();
    const btn = document.getElementById('btnApplyUpdate');
    const msgEl = document.getElementById('updateStatusMsg');
    msgEl.textContent = s.message || '';
    if (s.state === 'DOWNLOADING') {
      btn.disabled = true;
      btn.textContent = s.pct > 0 ? `Downloading... ${s.pct}%` : 'Downloading...';
    } else if (s.state === 'INSTALLING') {
      btn.disabled = true;
      btn.textContent = 'Installing update...';
      clearInterval(updatePollTimer);
      updatePollTimer = null;
    } else if (s.state === 'ERROR') {
      btn.disabled = false;
      btn.textContent = 'Update Now';
      clearInterval(updatePollTimer);
      updatePollTimer = null;
      alert(s.message || 'Update failed.');
    }
  } catch (e) {}
}

async function applyAppUpdate() {
  if (!latestUpdateInfo || !latestUpdateInfo.download_url) return;
  if (!confirm(`Download and install Blender Render Studio v${latestUpdateInfo.latest_version} now? The app will close briefly and relaunch automatically.`)) return;
  const btn = document.getElementById('btnApplyUpdate');
  btn.disabled = true;
  btn.textContent = 'Starting...';
  const res = await fetch('/api/update/apply', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ download_url: latestUpdateInfo.download_url, asset_name: latestUpdateInfo.asset_name })
  });
  const d = await res.json();
  if (!res.ok) {
    btn.disabled = false;
    btn.textContent = 'Update Now';
    alert(d.error || 'Failed to start update.');
    return;
  }
  if (!updatePollTimer) updatePollTimer = setInterval(pollUpdateStatus, 500);
}

const savedPrefs = loadUiPrefs();
if (savedPrefs && Array.isArray(savedPrefs.jobsDraft) && savedPrefs.jobsDraft.length) {
  jobs = savedPrefs.jobsDraft.map(x => makeJob(x));
} else {
  jobs = [makeJob()];
}
setMode(uiMode);
validatePaths();
loadDoctorAndHw();
setInterval(loadDoctorAndHw, 6000);
checkSession();
loadNotifier();
pollStatus();
setTimeout(() => checkForUpdate(false), 1800);
</script>
</body>
</html>
"""


class StudioState:
    def __init__(self, state_dir: Optional[str] = None, desktop_mode: bool = False) -> None:
        self.lock = threading.Lock()
        self.store = SessionStore(state_dir=state_dir)
        self.desktop_mode = bool(desktop_mode)
        self.running = False
        self.paused = False
        self.state = "IDLE"
        self.current_job = ""
        self.done_frames = 0
        self.total_frames = 0
        self.last_sec = 0.0
        self.eta_min = 0.0
        self.last_error = ""
        self.logs: Deque[str] = deque(maxlen=400)
        self.latest_preview_path = os.path.join(self.store.state_dir, "latest_preview.png")
        self.preview_label = ""
        self.preview_ts = 0.0
        self.pending_external_jobs: List[Dict[str, Any]] = []
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self.active_notifier: Optional[RemoteNotifier] = None
        self.update_state = "IDLE"
        self.update_pct = 0
        self.update_message = ""
        self.last_update_info: Optional[Dict[str, Any]] = None

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "version": __version__,
                "desktop_mode": self.desktop_mode,
                "colab_url": COLAB_NOTEBOOK_URL,
                "running": self.running,
                "paused": self.paused or self.pause_event.is_set(),
                "state": self.state,
                "current_job": self.current_job,
                "done_frames": self.done_frames,
                "total_frames": self.total_frames,
                "last_sec": self.last_sec,
                "eta_min": self.eta_min,
                "last_error": self.last_error,
                "has_preview": self.preview_ts > 0 and os.path.isfile(self.latest_preview_path),
                "preview_ts": self.preview_ts,
                "preview_label": self.preview_label,
                "pending_external_count": len(self.pending_external_jobs),
                "logs": list(self.logs),
            }

    def on_event(self, ev: Dict[str, Any]) -> None:
        with self.lock:
            msg = ev.get("message", "")
            if msg:
                self.logs.append(msg)
            kind = ev.get("type", "")
            if kind == "start":
                self.current_job = f"{ev.get('job_tag', '')} {ev.get('job_label', '')}".strip()
                self.done_frames = 0
                self.total_frames = 0
            elif kind == "unit_start":
                self.done_frames = int(ev.get("existing", 0))
                self.total_frames = int(ev.get("total", 0))
            elif kind == "progress":
                self.done_frames = int(ev.get("done", self.done_frames))
                self.total_frames = int(ev.get("total", self.total_frames))
                self.last_sec = float(ev.get("last_sec", 0.0))
                self.eta_min = float(ev.get("eta_min", 0.0))
            elif kind == "pause":
                self.paused = True
            elif kind == "resume":
                self.paused = False
            if ev.get("preview_path"):
                self.preview_ts = time.time()
                self.preview_label = f"{self.current_job} (f{ev.get('frame', '')})" if ev.get("frame") else self.current_job


def _pick_via_subprocess(mode: str) -> str:
    code = (
        "import tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        + (
            "p = filedialog.askopenfilename(title='Select Blender File (.blend)', filetypes=[('Blender', '*.blend'), ('All', '*.*')]); "
            if mode == "file"
            else "p = filedialog.askdirectory(title='Select Folder'); "
        )
        + "print(p or '')"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return (res.stdout or "").strip()


def _parse_jobs_from_payload(data: Dict[str, Any]) -> List[JobSpec]:
    if isinstance(data.get("jobs"), list) and len(data["jobs"]) > 0:
        return [job_from_dict(item, index=idx) for idx, item in enumerate(data["jobs"], start=1)]

    guard = GuardConfig(enabled=bool(data.get("guard_enabled", True)))
    preset = str(data.get("preset", "opsi_a_studio"))
    cam_mode = str(data.get("camera_mode", "auto"))
    f_range = str(data.get("frame_range", ""))
    allow_cpu = bool(data.get("allow_cpu", False))

    if data.get("queue_mode") and str(data.get("queue_text", "")).strip():
        return parse_queue_text(
            str(data["queue_text"]),
            preset=preset,
            camera_mode=cam_mode,
            frame_range=f_range,
            guard=guard,
            allow_cpu=allow_cpu,
        )

    in_spec = parse_target(str(data.get("input", "")), role="input")
    out_spec = parse_target(str(data.get("output", "")), role="output")
    f_start, f_end = parse_frame_range(f_range)
    raw_lbl = str(data.get("label", "")).strip()
    lbl = sanitize_label(raw_lbl) if raw_lbl else infer_label_from_input(in_spec)
    return [
        JobSpec(
            tag="P1",
            label=lbl,
            input_spec=in_spec,
            output_spec=out_spec,
            preset=preset,
            camera_mode=cam_mode,
            frame_start=f_start,
            frame_end=f_end,
            guard=guard,
            allow_cpu=allow_cpu,
        )
    ]


def _build_colab_payload_info(data: Dict[str, Any]) -> Dict[str, Any]:
    return build_colab_instructions(
        input_raw=str(data.get("input", "")),
        output_raw=str(data.get("output", "")),
        label=str(data.get("label", "")),
        queue_text=str(data.get("queue_text", "")) if data.get("queue_mode") else "",
        preset=str(data.get("preset", "opsi_a_studio")),
        camera_mode=str(data.get("camera_mode", "auto")),
        frame_range=str(data.get("frame_range", "")),
        max_crash_retries=int(data["max_crash_retries"]) if data.get("max_crash_retries") not in (None, "") else 2,
        on_job_error=str(data.get("on_job_error") or "skip"),
        resolution_scale=int(data["resolution_scale"]) if data.get("resolution_scale") else None,
        custom_samples=int(data["custom_samples"]) if data.get("custom_samples") else None,
        scene_name=str(data.get("scene_name") or ""),
        safety_guard=bool(data.get("safety_guard", True)),
    )


def _validate_job_item(item: Dict[str, Any]) -> Dict[str, Any]:
    in_raw = str(item.get("input") or "").strip()
    out_raw = str(item.get("output") or "").strip()
    if not in_raw or not out_raw:
        return {"ok": False, "message": "Missing path"}
    try:
        in_spec = parse_target(in_raw, role="input")
        out_spec = parse_target(out_raw, role="output")
    except Exception as e:
        return {"ok": False, "message": str(e)}
    if in_spec.kind == "local" and not os.path.isfile(in_spec.value):
        return {"ok": False, "message": ".blend file not found"}
    if in_spec.is_drive() or out_spec.is_drive():
        return {"ok": True, "message": "Drive OK"}
    return {"ok": True, "message": "Ready"}


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _resolve_bridge_state(state_dir: str) -> tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    cfg = load_desktop_settings(state_dir=state_dir)
    roots = detect_drive_roots()
    bridge_dir = ""
    saved_root = (cfg.get("bridge_root") or "").strip()
    if saved_root and os.path.isdir(saved_root):
        bridge_dir = saved_root
    if not bridge_dir:
        for r in roots:
            if r.get("bridge_exists") and os.path.isdir(str(r.get("bridge_path") or "")):
                bridge_dir = str(r["bridge_path"])
                break
    return cfg, roots, bridge_dir


def _bridge_status_payload(state: StudioState) -> Dict[str, Any]:
    cfg, roots, bridge_dir = _resolve_bridge_state(state.store.state_dir)
    active = bool(bridge_dir and os.path.isdir(bridge_dir))
    if active:
        progress = scan_bridge_output_progress(
            bridge_dir,
            auto_mirror=bool(cfg.get("auto_mirror_to_local", True)),
            mirror_frames=bool(cfg.get("mirror_frames", False)),
        )
        prev_p = str(progress.get("latest_preview_path") or "")
        if prev_p and os.path.isfile(prev_p):
            try:
                pmt = os.path.getmtime(prev_p)
                with state.lock:
                    if (not state.running) and pmt > state.preview_ts:
                        tmp_prev = f"{state.latest_preview_path}.{os.getpid()}.tmp"
                        shutil.copy2(prev_p, tmp_prev)
                        os.replace(tmp_prev, state.latest_preview_path)
                        state.preview_ts = pmt
                        state.preview_label = "Colab Bridge (Latest)"
            except OSError:
                pass
    else:
        progress = {
            "has_active_queue": False,
            "created_at": "",
            "jobs": [],
            "total_frames_synced": 0,
            "total_frames_expected": 0,
            "latest_preview_path": "",
            "all_videos_ready": False,
        }
    return {
        "ok": True,
        "bridge_active": active,
        "bridge_dir": bridge_dir,
        "settings": cfg,
        "detected_roots": roots,
        "progress": progress,
    }


def create_server(
    port: int = 8765,
    lan_mode: bool = False,
    state_dir: Optional[str] = None,
    pin: Optional[str] = None,
    native_picker: Optional[Callable[[str], str]] = None,
    desktop_mode: bool = False,
    on_update_exit: Optional[Callable[[], None]] = None,
) -> ThreadingHTTPServer:
    state = StudioState(state_dir=state_dir, desktop_mode=desktop_mode)
    lan_pin = pin or (f"{secrets.randbelow(10000):04d}" if lan_mode else "")

    def _pick_path(mode: str) -> str:
        if native_picker is not None:
            return native_picker(mode) or ""
        if getattr(sys, "frozen", False):
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            try:
                if mode == "file":
                    return (
                        filedialog.askopenfilename(
                            title="Select Blender File (.blend)",
                            filetypes=[("Blender", "*.blend"), ("All", "*.*")],
                        )
                        or ""
                    )
                return filedialog.askdirectory(title="Select Folder") or ""
            finally:
                root.destroy()
        return _pick_via_subprocess(mode)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _check_pin(self, query: Dict[str, List[str]]) -> bool:
            if not lan_mode:
                return True
            hdr = (self.headers.get("X-BRS-Pin") or "").strip()
            qpin = (query.get("pin", [""])[0] or "").strip()
            cookie_hdr = self.headers.get("Cookie") or ""
            cpin = ""
            if cookie_hdr:
                c = SimpleCookie()
                c.load(cookie_hdr)
                if "brs_pin" in c:
                    cpin = c["brs_pin"].value.strip()
            return bool(lan_pin) and (hdr == lan_pin or qpin == lan_pin or cpin == lan_pin)

        def _send_json(self, obj: Any, code: int = HTTPStatus.OK) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            ln = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(ln) if ln > 0 else b"{}"
            return json.loads(body.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if path == "/":
                if lan_mode and not self._check_pin(query):
                    has_bad = "pin" in query
                    err_html = '<div class="err">Invalid PIN, please try again.</div>' if has_bad else ""
                    raw = _PIN_LOGIN_HTML.replace("__ERR__", err_html).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                lan_pill = f'<span class="chip chip-ok">LAN PIN: {lan_pin}</span>' if lan_mode else ""
                html_doc = (
                    _HTML_PAGE.replace("__VER__", __version__)
                    .replace("__LAN_PILL__", lan_pill)
                    .replace("__COLAB_URL__", COLAB_NOTEBOOK_URL)
                )
                raw = html_doc.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                if lan_mode and (query.get("pin", [""])[0] == lan_pin):
                    self.send_header("Set-Cookie", f"brs_pin={lan_pin}; HttpOnly; SameSite=Lax; Path=/")
                self.end_headers()
                self.wfile.write(raw)
                return

            if not self._check_pin(query):
                self._send_json({"error": "Invalid or missing LAN PIN."}, HTTPStatus.UNAUTHORIZED)
                return

            if path == "/api/doctor":
                self._send_json(run_doctor())
            elif path == "/api/hardware":
                self._send_json(get_live_hardware_stats())
            elif path == "/api/status":
                self._send_json(state.snapshot())
            elif path == "/api/session":
                self._send_json({"session": state.store.load_session()})
            elif path == "/api/history":
                self._send_json({"history": state.store.load_history()})
            elif path == "/api/notifier":
                self._send_json(state.store.load_notifier_config())
            elif path == "/api/bridge/status":
                self._send_json(_bridge_status_payload(state))
            elif path == "/api/update/check":
                info = check_for_updates()
                with state.lock:
                    state.last_update_info = info
                self._send_json(info)
            elif path == "/api/update/status":
                with state.lock:
                    self._send_json(
                        {
                            "state": state.update_state,
                            "pct": state.update_pct,
                            "message": state.update_message,
                            "info": state.last_update_info,
                            "releases_url": RELEASES_PAGE_URL,
                        }
                    )
            elif path == "/api/logs.txt":
                with state.lock:
                    txt = "\n".join(state.logs) + "\n"
                raw = txt.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="render_studio_log.txt"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif path == "/api/preview-latest":
                if not os.path.isfile(state.latest_preview_path):
                    self._send_json({"error": "No preview available yet"}, HTTPStatus.NOT_FOUND)
                    return
                with open(state.latest_preview_path, "rb") as fh:
                    raw = fh.read()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            if not self._check_pin(query):
                self._send_json({"error": "Invalid or missing LAN PIN."}, HTTPStatus.UNAUTHORIZED)
                return

            if path == "/api/pick-file":
                self._send_json({"path": _pick_path("file")})
            elif path == "/api/pick-folder":
                self._send_json({"path": _pick_path("folder")})
            elif path == "/api/open-folder":
                if lan_mode:
                    self._send_json(
                        {"error": "Opening PC File Explorer is disabled in LAN mode for security."},
                        HTTPStatus.FORBIDDEN,
                    )
                    return
                try:
                    data = self._read_json()
                    raw_path = str(data.get("path") or "").strip()
                    if not raw_path:
                        self._send_json({"error": "Local folder does not exist yet or is not a PC folder."}, HTTPStatus.BAD_REQUEST)
                        return
                    spec = parse_target(raw_path, role="output")
                    if spec.kind != "local" or not os.path.isdir(spec.value):
                        self._send_json({"error": "Local folder does not exist yet or is not a PC folder."}, HTTPStatus.BAD_REQUEST)
                        return
                    abs_path = os.path.abspath(spec.value)
                    if sys.platform.startswith("win"):
                        os.startfile(abs_path)  # type: ignore[attr-defined]
                    elif sys.platform == "darwin":
                        subprocess.Popen(["open", abs_path])
                    else:
                        subprocess.Popen(["xdg-open", abs_path])
                    self._send_json({"ok": True, "path": abs_path})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/scan-folder":
                try:
                    data = self._read_json()
                    folder = str(data.get("folder") or "").strip() or _pick_path("folder")
                    if not folder:
                        self._send_json({"folder": "", "files": []})
                        return
                    files = scan_blend_folder(folder, recursive=bool(data.get("recursive", False)))
                    self._send_json({"folder": folder, "files": files})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/bridge/config":
                try:
                    data = self._read_json()
                    save_data = dict(data)
                    raw_root = str(data.get("bridge_root") or "").strip()
                    if raw_root:
                        save_data["bridge_root"] = ensure_bridge_folder(raw_root)
                    save_desktop_settings(save_data, state_dir=state.store.state_dir)
                    self._send_json(_bridge_status_payload(state))
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/bridge/stage-and-open":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    raw_root = str(data.get("bridge_root") or "").strip()
                    if raw_root:
                        bridge_dir = ensure_bridge_folder(raw_root)
                        save_desktop_settings({"bridge_root": bridge_dir}, state_dir=state.store.state_dir)
                    else:
                        _, _, bridge_dir = _resolve_bridge_state(state.store.state_dir)
                    if not bridge_dir:
                        raise ValueError("Select & enable a Google Drive Bridge folder first.")
                    res = stage_jobs_for_colab_bridge(jobs, bridge_dir)
                    if data.get("open_browser", True):
                        webbrowser.open(COLAB_NOTEBOOK_URL)
                    self._send_json(res)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/install-addon":
                try:
                    self._send_json(install_blender_addon_to_local_blenders())
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/update/apply":
                if lan_mode:
                    self._send_json({"error": "Updates can only be triggered from the main PC."}, HTTPStatus.FORBIDDEN)
                    return
                with state.lock:
                    if state.update_state in ("DOWNLOADING", "INSTALLING"):
                        self._send_json({"error": "An update is already in progress."}, HTTPStatus.CONFLICT)
                        return
                try:
                    data = self._read_json()
                    info = check_for_updates()
                    dl_url = str(data.get("download_url") or info.get("download_url") or "").strip()
                    asset_name = str(data.get("asset_name") or info.get("asset_name") or "").strip()
                    if not dl_url or (not data.get("download_url") and not info.get("update_available")):
                        raise ValueError(info.get("error") or "No update installer is ready to download.")
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    return

                with state.lock:
                    state.update_state = "DOWNLOADING"
                    state.update_pct = 0
                    state.update_message = "Downloading new installer..."

                def _run_update() -> None:
                    try:
                        def _on_prog(done: int, total: int) -> None:
                            pct = int(done * 100 / total) if total > 0 else 0
                            with state.lock:
                                state.update_pct = min(99, pct)
                                mb_d = done / 1048576
                                mb_t = total / 1048576 if total > 0 else 0
                                state.update_message = (
                                    f"Downloading {pct}% ({mb_d:.1f}/{mb_t:.1f} MB)..."
                                    if total > 0
                                    else f"Downloading {mb_d:.1f} MB..."
                                )

                        exe_path = download_installer(dl_url, filename=asset_name or None, progress_cb=_on_prog)
                        with state.lock:
                            state.update_state = "INSTALLING"
                            state.update_pct = 100
                            state.update_message = "Installing update & relaunching app..."
                        launch_installer_update(exe_path, on_exit_cb=on_update_exit)
                    except Exception as err:
                        with state.lock:
                            state.update_state = "ERROR"
                            state.update_message = f"Update failed: {err}"

                threading.Thread(target=_run_update, daemon=True).start()
                self._send_json({"ok": True, "state": "DOWNLOADING"})
            elif path == "/api/validate-jobs":
                try:
                    data = self._read_json()
                    res = [_validate_job_item(x) for x in (data.get("jobs") or [])]
                    self._send_json({"results": res})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/queue/append":
                try:
                    data = self._read_json()
                    item = {
                        "label": str(data.get("label") or ""),
                        "input": str(data.get("input") or ""),
                        "output": str(data.get("output") or ""),
                        "preset": str(data.get("preset") or "opsi_a_studio"),
                        "camera_mode": str(data.get("camera_mode") or "auto"),
                        "frames": str(data.get("frames") or ""),
                    }
                    with state.lock:
                        state.pending_external_jobs.append(item)
                        cnt = len(state.pending_external_jobs)
                    self._send_json({"ok": True, "queued": cnt})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/queue/consume-external":
                with state.lock:
                    items = list(state.pending_external_jobs)
                    state.pending_external_jobs.clear()
                self._send_json({"items": items})
            elif path == "/api/session/clear":
                state.store.clear_session()
                self._send_json({"ok": True})
            elif path == "/api/notifier":
                try:
                    saved = state.store.save_notifier_config(self._read_json())
                    self._send_json(saved)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/test-notify":
                cfg_d = state.store.load_notifier_config()
                cfg = NotifierConfig(**cfg_d)
                if not cfg.is_enabled():
                    self._send_json(
                        {"error": "Enter a Telegram Bot Token + Chat ID or Discord Webhook URL first."},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                RemoteNotifier(cfg).send_message(f"✅ Test notification from Blender Render Studio v{__version__} succeeded!")
                self._send_json({"ok": True, "message": "Test message sent!"})
            elif path == "/api/colab-config":
                try:
                    info = _build_colab_payload_info(self._read_json())
                    self._send_json(info)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/colab-notebook":
                try:
                    info = _build_colab_payload_info(self._read_json())
                    if not info.get("MULTI_JOB_QUEUE") and (not info.get("INPUT_BLEND") or not info.get("OUTPUT_FOLDER")):
                        raise ValueError("Enter a .blend file and output folder first.")
                    prefill_nb = dict(info)
                    prefill_nb["QUICK_CONFIG"] = ""
                    nb = build_notebook(prefill=prefill_nb)
                    raw_lbl = info.get("JOB_LABEL") or ("BatchQueue" if info.get("mode") == "queue" else "RenderJob")
                    safe_lbl = sanitize_label(str(raw_lbl), "RenderJob")
                    self._send_json(
                        {
                            "filename": f"Blender_Render_Studio_{safe_lbl}.ipynb",
                            "content": json.dumps(nb, indent=2, ensure_ascii=False),
                            "warnings": info.get("warnings", []),
                            "quick_config": info.get("QUICK_CONFIG", ""),
                        }
                    )
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/export-script":
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    shell = "sh" if str(data.get("shell", "bat")).lower() == "sh" else "bat"
                    post_act = str(data.get("post_action") or "none")
                    content = generate_batch_script(jobs, shell=shell, post_action=post_act)
                    self._send_json({"filename": f"render_queue.{shell}", "content": content})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif path == "/api/start-local":
                with state.lock:
                    if state.running:
                        self._send_json({"error": "A render job is already running."}, HTTPStatus.CONFLICT)
                        return
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                    post_action = str(data.get("post_action") or "none")
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    return

                with state.lock:
                    state.running = True
                    state.paused = False
                    state.state = "RUNNING"
                    state.last_error = ""
                    state.logs.clear()
                    state.cancel_event.clear()
                    state.pause_event.clear()

                state.store.save_session(jobs, status="RUNNING", current_index=0)
                ncfg_d = state.store.load_notifier_config()
                ncfg = NotifierConfig(**ncfg_d)
                notifier: Optional[RemoteNotifier] = None
                if ncfg.is_enabled():
                    notifier = RemoteNotifier(
                        ncfg,
                        status_provider=lambda: (
                            f"💻 Local PC | Job: {state.current_job or '-'} | State: {'PAUSED' if state.pause_event.is_set() else state.state}\n"
                            f"🎞️ Frames: {state.done_frames}/{state.total_frames} | ETA {state.eta_min:.1f}m"
                        ),
                        preview_provider=lambda: state.latest_preview_path,
                        on_pause=state.pause_event.set,
                        on_resume=state.pause_event.clear,
                        on_stop=state.cancel_event.set,
                    )
                    notifier.start_bot_polling()
                    state.active_notifier = notifier

                def _worker() -> None:
                    was_cancelled = False
                    try:
                        results = run_queue(
                            jobs,
                            backend="local",
                            cancel_event=state.cancel_event,
                            pause_event=state.pause_event,
                            event_cb=state.on_event,
                            notifier=notifier,
                            preview_out_path=state.latest_preview_path,
                        )
                        for r in results:
                            units = r.get("units") or {}
                            f_ok = sum(u.get("frames_ok", 0) for u in units.values()) if units else 0
                            f_exp = sum(u.get("frames_expected", 0) for u in units.values()) if units else 0
                            state.store.append_history(
                                {
                                    "tag": r.get("project", "P1"),
                                    "label": r.get("label", "-"),
                                    "backend": r.get("backend", "local"),
                                    "status": "DONE" if r.get("all_complete") else r.get("status", "INCOMPLETE"),
                                    "frames_ok": f_ok,
                                    "frames_expected": f_exp,
                                    "elapsed_sec": r.get("elapsed_sec", 0),
                                    "output": r.get("output", ""),
                                }
                            )
                        state.store.clear_session()
                        with state.lock:
                            state.state = "DONE"
                    except CancelledByUser:
                        was_cancelled = True
                        state.store.save_session(jobs, status="STOPPED", current_index=0)
                        with state.lock:
                            state.state = "STOPPED"
                            state.logs.append("Render cancelled by user.")
                    except Exception as err:
                        was_cancelled = True
                        state.store.save_session(jobs, status="ERROR", current_index=0)
                        with state.lock:
                            state.state = "ERROR"
                            state.last_error = str(err)
                            state.logs.append(f"ERROR: {err}")
                    finally:
                        if notifier:
                            notifier.stop_bot_polling()
                        with state.lock:
                            state.running = False
                            state.paused = False
                            state.pause_event.clear()
                            state.active_notifier = None
                        if (not was_cancelled) and post_action != "none":
                            try:
                                execute_post_render_action(post_action)
                            except Exception as pe:
                                with state.lock:
                                    state.logs.append(f"WARN_POST_ACTION: {pe}")

                threading.Thread(target=_worker, daemon=True).start()
                self._send_json({"ok": True, "jobs": len(jobs)})
            elif path == "/api/pause":
                state.pause_event.set()
                with state.lock:
                    state.paused = True
                self._send_json({"ok": True})
            elif path == "/api/resume":
                state.pause_event.clear()
                with state.lock:
                    state.paused = False
                self._send_json({"ok": True})
            elif path == "/api/stop":
                state.pause_event.clear()
                state.cancel_event.set()
                self._send_json({"ok": True})
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    class _StudioHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = sys.platform != "win32"

    bind_host = "0.0.0.0" if lan_mode else "127.0.0.1"
    try:
        srv: ThreadingHTTPServer = _StudioHTTPServer((bind_host, port), Handler)
    except OSError:
        srv = _StudioHTTPServer((bind_host, 0), Handler)
    setattr(srv, "lan_pin", lan_pin)
    setattr(srv, "lan_mode", lan_mode)
    return srv


def serve_ui(port: int = 8765, open_browser: bool = True, lan_mode: bool = False) -> None:
    server = create_server(port=port, lan_mode=lan_mode)
    actual_port = server.server_address[1]
    local_url = f"http://127.0.0.1:{actual_port}"
    lan_pin = getattr(server, "lan_pin", "")
    if lan_mode:
        lan_ip = _get_lan_ip()
        print("Blender Render Studio UI (LAN MODE) active!", flush=True)
        print(f" - Local PC : {local_url}/?pin={lan_pin}", flush=True)
        print(f" - Phone/Wi-Fi : http://{lan_ip}:{actual_port}/?pin={lan_pin}", flush=True)
        print(f" - LAN PIN  : {lan_pin}", flush=True)
        open_url = f"{local_url}/?pin={lan_pin}"
    else:
        print(f"Blender Render Studio UI v{__version__} running at: {local_url}", flush=True)
        open_url = local_url
    print("Press Ctrl+C to stop the server.", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(open_url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Blender Render Studio UI...", flush=True)
    finally:
        server.server_close()

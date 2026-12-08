from __future__ import annotations

from collections import deque
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from typing import Any, Deque, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL, __version__
from .cli import build_colab_instructions, generate_batch_script
from .config import (
    GuardConfig,
    JobSpec,
    infer_label_from_input,
    job_from_dict,
    job_to_dict,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, run_queue
from .environment import (
    execute_post_render_action,
    get_live_hardware_stats,
    run_doctor,
    scan_blend_folder,
)
from .notifier import NotifierConfig, RemoteNotifier
from .session import SessionStore


_PIN_LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Blender Render Studio — PIN LAN</title>
<style>
  body { background:#0f131a; color:#eef2f7; font-family:"Segoe UI",system-ui,sans-serif; display:flex; align-items:center; justify-content:center; min-height:100vh; margin:0; padding:20px; }
  .box { background:#171d27; border:1px solid #2c374b; border-radius:14px; padding:24px; max-width:380px; width:100%; }
  h2 { margin-top:0; font-size:20px; }
  input { width:100%; box-sizing:border-box; padding:12px; border-radius:9px; border:1px solid #2c374b; background:#0f131a; color:#fff; font-size:18px; letter-spacing:4px; text-align:center; margin:12px 0; }
  button { width:100%; padding:12px; border-radius:9px; border:0; background:#ff8a3d; color:#141414; font-weight:700; font-size:15px; cursor:pointer; }
  .err { color:#ff5c6c; font-size:13px; margin-bottom:8px; }
</style>
</head>
<body>
  <form class="box" method="GET" action="/">
    <h2>Blender Render Studio LAN</h2>
    <p style="color:#98a6bc;font-size:13px;">Masukkan 4 digit PIN yang tampil di layar PC untuk membuka dashboard.</p>
    __ERR__
    <input name="pin" type="password" inputmode="numeric" maxlength="12" placeholder="PIN" autofocus required />
    <button type="submit">Masuk Dashboard</button>
  </form>
</body>
</html>
"""


_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Blender Render Studio v2.0</title>
<style>
  :root {
    --bg: #0e1218;
    --panel: #161c26;
    --panel2: #1e2736;
    --border: #2b374b;
    --text: #eef2f7;
    --muted: #98a6bc;
    --accent: #ff8a3d;
    --blue: #4ea1ff;
    --green: #2ecc71;
    --warn: #f5b041;
    --red: #ff5c6c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 20px;
    background: var(--bg); color: var(--text);
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    line-height: 1.45;
  }
  .wrap { max-width: 1120px; margin: 0 auto; }
  .header { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
  h1 { margin: 0; font-size: 23px; font-weight: 700; }
  .pills { display: flex; gap: 8px; flex-wrap: wrap; }
  .pill { background: var(--panel2); border: 1px solid var(--border); padding: 6px 12px; border-radius: 999px; font-size: 12px; color: var(--muted); }
  .pill-ok { border-color: rgba(46,204,113,0.5); color: #9cf3bf; background: rgba(46,204,113,0.1); }
  .pill-bad { border-color: rgba(255,92,108,0.5); color: #ffb3bc; background: rgba(255,92,108,0.1); }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px; margin-bottom: 14px; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .grid3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
  .split { display: grid; grid-template-columns: 1.25fr 0.75fr; gap: 14px; }
  @media (max-width: 820px) { .grid2, .grid3, .split { grid-template-columns: 1fr; } }
  label { display: block; font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 5px; }
  input, select, textarea {
    width: 100%; background: var(--bg); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 8px 10px; font-size: 13px; font-family: inherit;
  }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .nowrap { flex-wrap: nowrap; }
  .btn {
    border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; cursor: pointer;
    font-size: 13px; font-weight: 600; color: var(--text); background: var(--panel2);
    transition: opacity .15s;
  }
  .btn:hover { opacity: .9; }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .btn-sm { padding: 5px 9px; font-size: 12px; }
  .btn-primary { background: var(--accent); color: #141414; border-color: transparent; }
  .btn-blue { background: var(--blue); color: #0c1420; border-color: transparent; }
  .btn-warn { background: var(--warn); color: #1a1204; border-color: transparent; }
  .btn-danger { background: var(--red); color: #fff; border-color: transparent; }
  .btn-green { background: var(--green); color: #07190e; border-color: transparent; }
  .job-card {
    background: var(--bg); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px; margin-bottom: 10px;
  }
  .job-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .progress-bar { width: 100%; height: 11px; background: var(--bg); border-radius: 999px; overflow: hidden; border: 1px solid var(--border); margin: 8px 0; }
  .progress-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--accent), var(--green)); transition: width .3s; }
  pre {
    background: #090c11; border: 1px solid var(--border); border-radius: 10px;
    padding: 10px; max-height: 220px; overflow: auto; font-size: 12px; margin: 8px 0 0 0;
    white-space: pre-wrap; word-break: break-word;
  }
  .preview-box {
    background: #090c11; border: 1px solid var(--border); border-radius: 10px;
    min-height: 190px; display: flex; align-items: center; justify-content: center; overflow: hidden;
  }
  .preview-box img { max-width: 100%; max-height: 240px; object-fit: contain; display: block; }
  .warn { background: rgba(245, 176, 65, 0.12); border: 1px solid rgba(245, 176, 65, 0.4); padding: 10px 12px; border-radius: 10px; font-size: 13px; color: #ffdca1; margin-bottom: 12px; }
  .banner { background: rgba(78, 161, 255, 0.12); border: 1px solid rgba(78, 161, 255, 0.45); padding: 10px 12px; border-radius: 10px; font-size: 13px; color: #cce4ff; margin-bottom: 12px; }
  .muted { color: var(--muted); font-size: 12px; }
  .hidden { display: none; }
  details summary { cursor: pointer; font-weight: 600; font-size: 14px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <h1>Blender Render Studio <span class="muted">v__VER__</span></h1>
      <div class="muted">Pilih file .blend + folder tujuan (Lokal atau Google Drive), atur antrean visual, render aman di PC atau Google Colab GPU.</div>
    </div>
    <div class="pills">
      <div id="envBadge" class="pill">Memeriksa PC...</div>
      <div id="hwBadge" class="pill">Hardware: -</div>
      __LAN_PILL__
    </div>
  </div>

  <div id="envWarn" class="warn hidden"></div>

  <div id="recoveryBanner" class="banner hidden">
    <div class="row" style="justify-content:space-between;">
      <span id="recoveryText">Ada sesi render sebelumnya yang belum selesai.</span>
      <div class="row">
        <button class="btn btn-sm btn-blue" type="button" onclick="restoreSession()">Muat &amp; Lanjutkan Antrean</button>
        <button class="btn btn-sm" type="button" onclick="dismissSession()">Abaikan</button>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between; margin-bottom:10px;">
      <div>
        <strong>1. Antrean Render Visual</strong>
        <span id="queueSummary" class="muted" style="margin-left:8px;">0 job aktif</span>
      </div>
      <div class="row">
        <button class="btn btn-sm btn-primary" type="button" onclick="addEmptyJob()">+ Tambah Job</button>
        <button class="btn btn-sm" type="button" onclick="importFolderBlends()">+ Import 1 Folder .blend</button>
        <button class="btn btn-sm" type="button" onclick="loadJsonFile()">Muat .JSON</button>
        <button class="btn btn-sm" type="button" onclick="saveJsonFile()">Simpan .JSON</button>
        <button class="btn btn-sm" type="button" onclick="exportBatchScript('bat')">Ekspor .BAT</button>
        <button class="btn btn-sm" type="button" onclick="exportBatchScript('sh')">Ekspor .SH</button>
      </div>
    </div>

    <div id="jobsList"></div>

    <div class="row" style="justify-content:space-between; margin-top:10px; padding-top:10px; border-top:1px solid var(--border);">
      <div class="row">
        <label style="margin:0;display:flex;align-items:center;gap:6px;cursor:pointer;">
          <input type="checkbox" id="guardEnabled" checked style="width:auto;" /> Safety Guard
        </label>
        <label style="margin:0;display:flex;align-items:center;gap:6px;cursor:pointer;">
          <input type="checkbox" id="allowCpu" style="width:auto;" /> Fallback CPU
        </label>
        <label style="margin:0;display:flex;align-items:center;gap:6px;cursor:pointer;">
          <input type="checkbox" id="chimeEnabled" checked style="width:auto;" /> Bunyi Selesai
        </label>
        <div class="row nowrap">
          <span class="muted">Jika Error:</span>
          <select id="onErrorPolicy" style="width:auto;padding:5px 8px;">
            <option value="skip">Skip &amp; Lanjut Job Berikutnya</option>
            <option value="stop">Hentikan Semua Antrean</option>
          </select>
        </div>
        <div class="row nowrap">
          <span class="muted">Setelah Selesai:</span>
          <select id="postAction" style="width:auto;padding:5px 8px;">
            <option value="none">Biarkan PC Nyala</option>
            <option value="sleep">Sleep PC</option>
            <option value="hibernate">Hibernate PC</option>
            <option value="shutdown">Shutdown PC (60 dtk)</option>
          </select>
        </div>
      </div>
      <div class="row">
        <button id="btnLocal" class="btn btn-primary" type="button" onclick="startLocal()">Render di PC (Lokal)</button>
        <button id="btnPause" class="btn btn-warn hidden" type="button" onclick="pauseLocal()">Pause (Tunggu Frame)</button>
        <button id="btnResume" class="btn btn-green hidden" type="button" onclick="resumeLocal()">Resume</button>
        <button id="btnStop" class="btn btn-danger hidden" type="button" onclick="stopLocal()">Stop</button>
        <button id="btnColab" class="btn btn-blue" type="button" onclick="prepColab()">Kirim ke Colab GPU</button>
      </div>
    </div>
  </div>

  <div id="colabBox" class="card hidden">
    <div class="row" style="justify-content:space-between;">
      <strong>Siap Jalankan di Google Colab GPU (G4 / L4 / T4)</strong>
      <a id="colabOpenLink" class="btn btn-blue btn-sm" target="_blank" rel="noopener" style="text-decoration:none;">Buka Colab 1-Klik</a>
    </div>
    <div id="colabWarn" class="warn hidden" style="margin-top:8px;"></div>
    <pre id="colabFields"></pre>
  </div>

  <div class="split">
    <div class="card">
      <div class="row" style="justify-content:space-between;">
        <strong>2. Progress &amp; Log Live</strong>
        <div class="row">
          <span id="statusText" class="muted">IDLE</span>
          <a class="btn btn-sm" href="/api/logs.txt" style="text-decoration:none;">Unduh Log .TXT</a>
        </div>
      </div>
      <div class="progress-bar"><div id="progressFill" class="progress-fill"></div></div>
      <div id="progressMeta" class="muted">Belum ada render berjalan.</div>
      <pre id="logBox">(Log render akan muncul di sini)</pre>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:8px;">
        <strong>3. Live Preview Frame</strong>
        <span id="previewMeta" class="muted">-</span>
      </div>
      <div class="preview-box">
        <img id="previewImg" class="hidden" alt="Preview Render" />
        <span id="previewEmpty" class="muted">Belum ada gambar preview.</span>
      </div>
    </div>
  </div>

  <div class="card">
    <details>
      <summary>4. Notifikasi &amp; Kontrol HP (Telegram Bot + Discord Webhook)</summary>
      <p class="muted" style="margin:8px 0;">Opsional. Bisa pantau &amp; kontrol render dari HP via Telegram (<code>/status</code>, <code>/preview</code>, <code>/pause</code>, <code>/resume</code>, <code>/stop</code>). Tersimpan lokal di <code>~/.blender-render-studio/notifier.json</code>.</p>
      <div class="grid3">
        <div><label>Telegram Bot Token</label><input id="tgToken" placeholder="123456:ABC..." /></div>
        <div><label>Telegram Chat ID</label><input id="tgChatId" placeholder="987654321" /></div>
        <div><label>Discord Webhook URL</label><input id="dcHook" placeholder="https://discord.com/api/webhooks/..." /></div>
      </div>
      <div class="row" style="margin-top:10px;">
        <button class="btn btn-sm btn-primary" type="button" onclick="saveNotifier()">Simpan Setelan Notifikasi</button>
        <button class="btn btn-sm" type="button" onclick="testNotifier()">Tes Kirim ke HP</button>
      </div>
    </details>
  </div>

  <div class="card">
    <details ontoggle="if(this.open) loadHistory()">
      <summary>5. Riwayat Render Terakhir</summary>
      <div id="historyBox" class="muted" style="margin-top:8px;">Memuat riwayat...</div>
    </details>
  </div>
</div>

<input type="file" id="jsonFileInput" accept=".json" class="hidden" onchange="handleJsonUpload(event)" />

<script>
let jobs = [];
let pollTimer = null;
let lastPreviewTs = 0;
let lastState = 'IDLE';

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
  };
}

function addEmptyJob(partial = {}) {
  jobs.push(makeJob(partial));
  renderJobs();
  validatePaths();
}

function duplicateJob(idx) {
  jobs.splice(idx + 1, 0, JSON.parse(JSON.stringify(jobs[idx])));
  renderJobs();
  validatePaths();
}

function moveJob(idx, dir) {
  const n = idx + dir;
  if (n < 0 || n >= jobs.length) return;
  [jobs[idx], jobs[n]] = [jobs[n], jobs[idx]];
  renderJobs();
}

function removeJob(idx) {
  jobs.splice(idx, 1);
  if (jobs.length === 0) jobs.push(makeJob());
  renderJobs();
}

function updateSummary() {
  const active = jobs.filter(j => j.enabled).length;
  document.getElementById('queueSummary').textContent = `${active} aktif dari ${jobs.length} job`;
}

function renderJobs() {
  const box = document.getElementById('jobsList');
  box.innerHTML = '';
  jobs.forEach((j, idx) => {
    const div = document.createElement('div');
    div.className = 'job-card';
    const pillClass = j.path_status ? (j.path_status.ok ? 'pill pill-ok' : 'pill pill-bad') : 'pill';
    const pillTxt = j.path_status ? j.path_status.message : 'Belum dicek';
    div.innerHTML = `
      <div class="job-head">
        <div class="row">
          <input type="checkbox" style="width:auto;" ${j.enabled ? 'checked' : ''} onchange="jobs[${idx}].enabled=this.checked;updateSummary();" />
          <strong>Job #${idx + 1}</strong>
          <input value="${escHtml(j.label)}" placeholder="Label (opsional)" style="width:170px;padding:5px 8px;" oninput="jobs[${idx}].label=this.value" />
          <span class="${pillClass}">${escHtml(pillTxt)}</span>
        </div>
        <div class="row">
          <button class="btn btn-sm" type="button" onclick="moveJob(${idx}, -1)">Naik</button>
          <button class="btn btn-sm" type="button" onclick="moveJob(${idx}, 1)">Turun</button>
          <button class="btn btn-sm" type="button" onclick="duplicateJob(${idx})">Duplikat</button>
          <button class="btn btn-sm btn-danger" type="button" onclick="removeJob(${idx})">Hapus</button>
        </div>
      </div>
      <div class="grid2">
        <div>
          <label>Input (.blend lokal / G:\\My Drive / Link Drive / UPLOAD_LOKAL)</label>
          <div class="row nowrap">
            <input value="${escHtml(j.input)}" placeholder="C:\\scene.blend atau https://drive.google.com/file/d/..." oninput="jobs[${idx}].input=this.value" onblur="validatePaths()" />
            <button class="btn btn-sm" type="button" onclick="pickJobFile(${idx})">Browse</button>
          </div>
        </div>
        <div>
          <label>Folder Tujuan (Lokal / G:\\My Drive / Link Folder Drive / DOWNLOAD_LOKAL)</label>
          <div class="row nowrap">
            <input value="${escHtml(j.output)}" placeholder="C:\\Output\\Hasil atau https://drive.google.com/drive/folders/..." oninput="jobs[${idx}].output=this.value" onblur="validatePaths()" />
            <button class="btn btn-sm" type="button" onclick="pickJobFolder(${idx})">Browse</button>
          </div>
        </div>
      </div>
      <div class="grid3" style="margin-top:8px;">
        <div>
          <label>Preset Kualitas</label>
          <select onchange="jobs[${idx}].preset=this.value">
            <option value="opsi_a_studio" ${j.preset==='opsi_a_studio'?'selected':''}>Opsi A Studio (128 samp, 16-bit AgX)</option>
            <option value="draft_fast" ${j.preset==='draft_fast'?'selected':''}>Draft Cepat (48 samp, 8-bit)</option>
            <option value="ultra_final" ${j.preset==='ultra_final'?'selected':''}>Ultra Final (256 samp, 16-bit)</option>
            <option value="preserve_blend" ${j.preset==='preserve_blend'?'selected':''}>Ikuti Setting Asli .blend</option>
          </select>
        </div>
        <div>
          <label>Kamera &amp; Frame Range</label>
          <div class="row nowrap">
            <select onchange="jobs[${idx}].camera_mode=this.value">
              <option value="auto" ${j.camera_mode==='auto'?'selected':''}>Auto Kamera</option>
              <option value="active_only" ${j.camera_mode==='active_only'?'selected':''}>Kamera Aktif</option>
              <option value="all_cameras" ${j.camera_mode==='all_cameras'?'selected':''}>Semua Kamera</option>
            </select>
            <input value="${escHtml(j.frames)}" placeholder="1..120 (kosong=semua)" oninput="jobs[${idx}].frames=this.value" />
          </div>
        </div>
        <div>
          <label>Override: Scale % / Samples / Scene</label>
          <div class="row nowrap">
            <input value="${escHtml(String(j.resolution_scale||''))}" placeholder="100%" title="Scale % (10..200)" oninput="jobs[${idx}].resolution_scale=this.value" />
            <input value="${escHtml(String(j.custom_samples||''))}" placeholder="Samp" title="Custom Cycles samples" oninput="jobs[${idx}].custom_samples=this.value" />
            <input value="${escHtml(j.scene_name||'')}" placeholder="Scene" title="Nama Scene (opsional)" oninput="jobs[${idx}].scene_name=this.value" />
          </div>
        </div>
      </div>
    `;
    box.appendChild(div);
  });
  updateSummary();
}

function escHtml(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

async function pickJobFile(idx) {
  const res = await fetch('/api/pick-file', {method:'POST'});
  const d = await res.json();
  if (d.path) { jobs[idx].input = d.path; renderJobs(); validatePaths(); }
}

async function pickJobFolder(idx) {
  const res = await fetch('/api/pick-folder', {method:'POST'});
  const d = await res.json();
  if (d.path) { jobs[idx].output = d.path; renderJobs(); validatePaths(); }
}

async function importFolderBlends() {
  const res = await fetch('/api/scan-folder', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({folder:''})
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Gagal membaca folder'); return; }
  if (!d.files || d.files.length === 0) { alert('Tidak ada file .blend di folder tersebut.'); return; }
  const outRoot = prompt('Masukkan folder tujuan utama untuk hasil render semua file di folder ini (bisa path lokal atau link folder Drive):', d.folder + '\\RENDERED');
  if (!outRoot) return;
  if (jobs.length === 1 && !jobs[0].input && !jobs[0].output) jobs = [];
  for (const fp of d.files) {
    const base = fp.split(/[\\/]/).pop().replace(/\.blend$/i, '');
    const out = outRoot.includes('drive.google.com') ? outRoot : (outRoot.replace(/[\\/]+$/, '') + '\\' + base);
    jobs.push(makeJob({label: base, input: fp, output: out}));
  }
  renderJobs();
  validatePaths();
}

async function validatePaths() {
  const res = await fetch('/api/validate-jobs', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({jobs})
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

async function startLocal() {
  const res = await fetch('/api/start-local', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(buildPayload())
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Gagal memulai render'); return; }
  pollStatus();
}

async function pauseLocal() { await fetch('/api/pause', {method:'POST'}); pollStatus(); }
async function resumeLocal() { await fetch('/api/resume', {method:'POST'}); pollStatus(); }
async function stopLocal() { await fetch('/api/stop', {method:'POST'}); pollStatus(); }

async function prepColab() {
  const active = jobs.filter(j => j.enabled);
  const payload = active.length > 1
    ? {
        queue_mode: true,
        queue_text: active.map(j => `${j.label || 'Job'} :: ${j.input} => ${j.output}`).join('\n'),
        preset: active[0]?.preset || 'opsi_a_studio',
        camera_mode: active[0]?.camera_mode || 'auto',
        frame_range: active[0]?.frames || '',
        resolution_scale: active[0]?.resolution_scale || null,
        custom_samples: active[0]?.custom_samples || null,
        scene_name: active[0]?.scene_name || '',
      }
    : {
        queue_mode: false,
        input: active[0]?.input || '',
        output: active[0]?.output || '',
        label: active[0]?.label || '',
        preset: active[0]?.preset || 'opsi_a_studio',
        camera_mode: active[0]?.camera_mode || 'auto',
        frame_range: active[0]?.frames || '',
        resolution_scale: active[0]?.resolution_scale || null,
        custom_samples: active[0]?.custom_samples || null,
        scene_name: active[0]?.scene_name || '',
      };
  const res = await fetch('/api/colab-config', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Input belum valid'); return; }
  document.getElementById('colabBox').classList.remove('hidden');
  document.getElementById('colabOpenLink').href = d.colab_url;
  const cw = document.getElementById('colabWarn');
  if (d.warnings && d.warnings.length) {
    cw.textContent = d.warnings.join('\n');
    cw.classList.remove('hidden');
  } else {
    cw.classList.add('hidden');
  }
  const lines = [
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
}

function saveJsonFile() {
  const blob = new Blob([JSON.stringify(jobs, null, 2)], {type:'application/json'});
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
        renderJobs();
        validatePaths();
      }
    } catch (e) { alert('File JSON tidak valid: ' + e); }
  };
  rd.readAsText(f);
}

async function exportBatchScript(shell) {
  const res = await fetch('/api/export-script', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({...buildPayload(), shell})
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Gagal ekspor script'); return; }
  const blob = new Blob([d.content], {type:'text/plain'});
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
  document.getElementById('progressFill').style.width = pct + '%';
  document.getElementById('progressMeta').textContent = s.running || s.done_frames > 0
    ? `Job: ${s.current_job || '-'} | Frame ${s.done_frames}/${s.total_frames} (${pct}%) | Last ${s.last_sec.toFixed(1)}s | ETA ${s.eta_min.toFixed(1)}m`
    : (s.last_error || 'Siap.');

  const lb = document.getElementById('logBox');
  lb.textContent = (s.logs && s.logs.length) ? s.logs.join('\n') : '(Belum ada log)';
  lb.scrollTop = lb.scrollHeight;

  if (s.has_preview && s.preview_ts !== lastPreviewTs) {
    lastPreviewTs = s.preview_ts;
    const img = document.getElementById('previewImg');
    img.src = '/api/preview-latest?t=' + s.preview_ts;
    img.classList.remove('hidden');
    document.getElementById('previewEmpty').classList.add('hidden');
    document.getElementById('previewMeta').textContent = s.preview_label || 'Terbaru';
  }

  if (s.pending_external_count > 0) {
    const cr = await fetch('/api/queue/consume-external', {method:'POST'});
    const cd = await cr.json();
    if (cd.items && cd.items.length) {
      if (jobs.length === 1 && !jobs[0].input && !jobs[0].output) jobs = [];
      cd.items.forEach(item => jobs.push(makeJob(item)));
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
    const bl = (d.blenders && d.blenders.length) ? ('Blender ' + d.blenders[0].version) : 'No Local Blender';
    document.getElementById('envBadge').textContent = `${d.gpu.gpu_name} | ${bl} | ${d.ffmpeg ? 'FFmpeg OK' : 'No FFmpeg'}`;
    const warnBox = document.getElementById('envWarn');
    if (d.notes && d.notes.length) { warnBox.textContent = d.notes.join(' '); warnBox.classList.remove('hidden'); }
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
      `Ada sesi terputus (${d.session.status}, ${d.session.updated_at}) dengan ${d.session.jobs.length} job. Frame yang sudah jadi akan otomatis dilewati.`;
    document.getElementById('recoveryBanner').classList.remove('hidden');
  }
}

function restoreSession() {
  if (!window._savedSession) return;
  jobs = window._savedSession.jobs.map(x => makeJob(x));
  renderJobs();
  validatePaths();
  document.getElementById('recoveryBanner').classList.add('hidden');
}

async function dismissSession() {
  await fetch('/api/session/clear', {method:'POST'});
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
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({
      telegram_token: document.getElementById('tgToken').value,
      telegram_chat_id: document.getElementById('tgChatId').value,
      discord_webhook: document.getElementById('dcHook').value,
    })
  });
  alert(res.ok ? 'Setelan notifikasi tersimpan!' : 'Gagal menyimpan.');
}

async function testNotifier() {
  await saveNotifier();
  const res = await fetch('/api/test-notify', {method:'POST'});
  const d = await res.json();
  alert(res.ok ? (d.message || 'Pesan tes dikirim!') : (d.error || 'Gagal mengirim.'));
}

async function loadHistory() {
  const res = await fetch('/api/history');
  if (!res.ok) return;
  const d = await res.json();
  const rows = d.history || [];
  const box = document.getElementById('historyBox');
  if (!rows.length) { box.textContent = 'Belum ada riwayat render.'; return; }
  box.innerHTML = '<table><tr><th>Waktu</th><th>Label</th><th>Status</th><th>Frame</th><th>Durasi</th><th>Output</th></tr>' +
    rows.slice(0, 20).map(r => `<tr><td>${escHtml(r.timestamp)}</td><td>${escHtml(r.label)}</td><td>${escHtml(r.status)}</td><td>${r.frames_ok}/${r.frames_expected}</td><td>${Math.round((r.elapsed_sec||0)/60*10)/10}m</td><td>${escHtml(r.output)}</td></tr>`).join('') +
    '</table>';
}

addEmptyJob();
loadDoctorAndHw();
setInterval(loadDoctorAndHw, 6000);
checkSession();
loadNotifier();
pollStatus();
</script>
</body>
</html>
"""


class StudioState:
    def __init__(self, state_dir: Optional[str] = None) -> None:
        self.lock = threading.Lock()
        self.store = SessionStore(state_dir=state_dir)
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

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "version": __version__,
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
            "p = filedialog.askopenfilename(title='Pilih File Blender (.blend)', filetypes=[('Blender', '*.blend'), ('All', '*.*')]); "
            if mode == "file"
            else "p = filedialog.askdirectory(title='Pilih Folder'); "
        )
        + "print(p or '')"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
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


def _validate_job_item(item: Dict[str, Any]) -> Dict[str, Any]:
    in_raw = str(item.get("input") or "").strip()
    out_raw = str(item.get("output") or "").strip()
    if not in_raw or not out_raw:
        return {"ok": False, "message": "Isi input & folder tujuan"}
    try:
        in_spec = parse_target(in_raw, role="input")
        out_spec = parse_target(out_raw, role="output")
    except Exception as e:
        return {"ok": False, "message": str(e)}
    if in_spec.kind == "local" and not os.path.isfile(in_spec.value):
        return {"ok": False, "message": "File .blend lokal belum ditemukan"}
    if in_spec.is_drive() or out_spec.is_drive():
        return {"ok": True, "message": "Google Drive OK"}
    return {"ok": True, "message": "Siap (Lokal)"}


def _get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def create_server(
    port: int = 8765,
    lan_mode: bool = False,
    state_dir: Optional[str] = None,
    pin: Optional[str] = None,
) -> ThreadingHTTPServer:
    state = StudioState(state_dir=state_dir)
    lan_pin = pin or (f"{secrets.randbelow(10000):04d}" if lan_mode else "")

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
                    err_html = '<div class="err">PIN salah, coba lagi.</div>' if has_bad else ""
                    raw = _PIN_LOGIN_HTML.replace("__ERR__", err_html).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                lan_pill = f'<div class="pill pill-ok">LAN Aktif (PIN: {lan_pin})</div>' if lan_mode else ""
                html_doc = _HTML_PAGE.replace("__VER__", __version__).replace("__LAN_PILL__", lan_pill)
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
                self._send_json({"error": "PIN LAN tidak valid atau belum diisi."}, HTTPStatus.UNAUTHORIZED)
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
                    self._send_json({"error": "Belum ada preview"}, HTTPStatus.NOT_FOUND)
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
                self._send_json({"error": "PIN LAN tidak valid atau belum diisi."}, HTTPStatus.UNAUTHORIZED)
                return

            if path == "/api/pick-file":
                self._send_json({"path": _pick_via_subprocess("file")})
            elif path == "/api/pick-folder":
                self._send_json({"path": _pick_via_subprocess("folder")})
            elif path == "/api/scan-folder":
                try:
                    data = self._read_json()
                    folder = str(data.get("folder") or "").strip() or _pick_via_subprocess("folder")
                    if not folder:
                        self._send_json({"folder": "", "files": []})
                        return
                    files = scan_blend_folder(folder, recursive=bool(data.get("recursive", False)))
                    self._send_json({"folder": folder, "files": files})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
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
                    self._send_json({"error": "Isi Telegram Bot Token + Chat ID atau Discord Webhook terlebih dahulu."}, HTTPStatus.BAD_REQUEST)
                    return
                RemoteNotifier(cfg).send_message("✅ Tes notifikasi dari Blender Render Studio v2.0.0 berhasil!")
                self._send_json({"ok": True, "message": "Pesan tes dikirim!"})
            elif path == "/api/colab-config":
                try:
                    data = self._read_json()
                    info = build_colab_instructions(
                        input_raw=str(data.get("input", "")),
                        output_raw=str(data.get("output", "")),
                        label=str(data.get("label", "")),
                        queue_text=str(data.get("queue_text", "")) if data.get("queue_mode") else "",
                        preset=str(data.get("preset", "opsi_a_studio")),
                        camera_mode=str(data.get("camera_mode", "auto")),
                        frame_range=str(data.get("frame_range", "")),
                        resolution_scale=int(data["resolution_scale"]) if data.get("resolution_scale") else None,
                        custom_samples=int(data["custom_samples"]) if data.get("custom_samples") else None,
                        scene_name=str(data.get("scene_name") or ""),
                    )
                    self._send_json(info)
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
                        self._send_json({"error": "Sudah ada render yang berjalan."}, HTTPStatus.CONFLICT)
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
                            f"💻 PC Lokal | Job: {state.current_job or '-'} | State: {'PAUSED' if state.pause_event.is_set() else state.state}\n"
                            f"🎞️ Frame: {state.done_frames}/{state.total_frames} | ETA {state.eta_min:.1f}m"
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
                            state.logs.append("Render dihentikan oleh user.")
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

    bind_host = "0.0.0.0" if lan_mode else "127.0.0.1"
    try:
        srv = ThreadingHTTPServer((bind_host, port), Handler)
    except OSError:
        srv = ThreadingHTTPServer((bind_host, 0), Handler)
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
        print(f"Blender Render Studio UI (LAN MODE) aktif!", flush=True)
        print(f" - PC Lokal : {local_url}/?pin={lan_pin}", flush=True)
        print(f" - HP/Wi-Fi : http://{lan_ip}:{actual_port}/?pin={lan_pin}", flush=True)
        print(f" - PIN LAN  : {lan_pin}", flush=True)
        open_url = f"{local_url}/?pin={lan_pin}"
    else:
        print(f"Blender Render Studio UI v{__version__} aktif di: {local_url}", flush=True)
        open_url = local_url
    print("Tekan Ctrl+C untuk menutup server.", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(open_url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMenutup Blender Render Studio UI...", flush=True)
    finally:
        server.server_close()

from __future__ import annotations

from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Deque, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL, __version__
from .cli import build_colab_instructions
from .config import GuardConfig, JobSpec, PRESETS, infer_label_from_input, parse_frame_range, parse_queue_text, parse_target, sanitize_label
from .engine import CancelledByUser, run_queue
from .environment import run_doctor


_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Blender Render Studio</title>
<style>
  :root {
    --bg: #0f131a;
    --panel: #171d27;
    --panel2: #1f2735;
    --border: #2c374b;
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
    margin: 0; padding: 24px;
    background: var(--bg); color: var(--text);
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    line-height: 1.5;
  }
  .wrap { max-width: 980px; margin: 0 auto; }
  .header { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 18px; }
  h1 { margin: 0; font-size: 24px; font-weight: 700; }
  .pill { background: var(--panel2); border: 1px solid var(--border); padding: 6px 12px; border-radius: 999px; font-size: 13px; color: var(--muted); }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 18px; margin-bottom: 16px; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 720px) { .grid2 { grid-template-columns: 1fr; } }
  label { display: block; font-size: 13px; font-weight: 600; color: var(--muted); margin-bottom: 6px; }
  input, select, textarea {
    width: 100%; background: var(--bg); color: var(--text);
    border: 1px solid var(--border); border-radius: 9px;
    padding: 10px 12px; font-size: 14px; font-family: inherit;
  }
  textarea { min-height: 92px; font-family: Consolas, monospace; font-size: 13px; }
  .row { display: flex; gap: 8px; align-items: center; }
  .btn {
    border: 0; border-radius: 9px; padding: 10px 15px; cursor: pointer;
    font-size: 14px; font-weight: 600; color: #fff; background: var(--panel2);
    border: 1px solid var(--border); transition: opacity .15s;
  }
  .btn:hover { opacity: .9; }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .btn-primary { background: var(--accent); color: #141414; border-color: transparent; }
  .btn-blue { background: var(--blue); color: #0c1420; border-color: transparent; }
  .btn-danger { background: var(--red); color: #fff; border-color: transparent; }
  .checks { display: flex; flex-wrap: wrap; gap: 18px; margin-top: 12px; font-size: 14px; }
  .checks label { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--text); font-weight: 500; cursor: pointer; }
  .checks input { width: auto; }
  .progress-bar { width: 100%; height: 12px; background: var(--bg); border-radius: 999px; overflow: hidden; border: 1px solid var(--border); margin: 10px 0; }
  .progress-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--accent), var(--green)); transition: width .3s; }
  pre {
    background: #090c11; border: 1px solid var(--border); border-radius: 10px;
    padding: 12px; max-height: 260px; overflow: auto; font-size: 12px; margin: 10px 0 0 0;
    white-space: pre-wrap; word-break: break-word;
  }
  .warn { background: rgba(245, 176, 65, 0.12); border: 1px solid rgba(245, 176, 65, 0.4); padding: 10px 12px; border-radius: 10px; font-size: 13px; color: #ffdca1; margin-top: 10px; }
  .muted { color: var(--muted); font-size: 13px; }
  .hidden { display: none; }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <h1>Blender Render Studio</h1>
      <div class="muted">Kasih file .blend + folder tujuan (Lokal atau Google Drive), langsung jalan di PC atau Google Colab GPU.</div>
    </div>
    <div id="envBadge" class="pill">Memeriksa PC...</div>
  </div>

  <div id="envWarn" class="warn hidden"></div>

  <div class="card">
    <div class="row" style="justify-content:space-between; margin-bottom:12px;">
      <strong>1. File &amp; Folder Tujuan</strong>
      <label style="display:flex;align-items:center;gap:6px;margin:0;cursor:pointer;">
        <input type="checkbox" id="queueToggle" style="width:auto;" onchange="toggleQueueMode()" />
        Mode Antrean Banyak File (Batch)
      </label>
    </div>

    <div id="singleBox">
      <div style="margin-bottom:12px;">
        <label>File Blender (.blend lokal, path G:\My Drive, atau link Google Drive)</label>
        <div class="row">
          <input id="inputPath" placeholder="Contoh: C:\Project\scene.blend atau https://drive.google.com/file/d/..." />
          <button class="btn" type="button" onclick="pickFile()">Browse File...</button>
        </div>
      </div>
      <div class="grid2">
        <div>
          <label>Folder Tujuan Hasil Render (Folder PC, G:\My Drive, atau link Folder Drive)</label>
          <div class="row">
            <input id="outputPath" placeholder="Contoh: C:\Output\Hasil atau https://drive.google.com/drive/folders/..." />
            <button class="btn" type="button" onclick="pickFolder()">Browse Folder...</button>
          </div>
        </div>
        <div>
          <label>Nama Label (Opsional)</label>
          <input id="jobLabel" placeholder="Otomatis dari nama file .blend" />
        </div>
      </div>
    </div>

    <div id="queueBox" class="hidden">
      <label>Antrean Banyak Project (1 baris = 1 project: <code>Label :: Input =&gt; Output</code>)</label>
      <textarea id="queueText" placeholder="Video1 :: C:\A\scene1.blend => C:\Output\Video1&#10;Video2 :: https://drive.google.com/file/d/... => https://drive.google.com/drive/folders/..."></textarea>
    </div>

    <div class="grid2" style="margin-top:14px;">
      <div>
        <label>Preset Kualitas</label>
        <select id="preset">
          <option value="opsi_a_studio">Opsi A Studio — Seimbang &amp; Tajam (128 samples, 16-bit PNG/AgX)</option>
          <option value="draft_fast">Draft Cepat — Preview/Test (48 samples, 8-bit)</option>
          <option value="ultra_final">Ultra Final — Maksimal (256 samples, 16-bit)</option>
          <option value="preserve_blend">Ikuti Setting Asli File .blend</option>
        </select>
      </div>
      <div>
        <label>Mode Kamera &amp; Frame Range</label>
        <div class="row">
          <select id="cameraMode">
            <option value="auto">Otomatis (Timeline Markers / Multi-Cam / Utama)</option>
            <option value="active_only">Kamera Aktif Saja</option>
            <option value="all_cameras">Render Semua Kamera Bergantian</option>
          </select>
          <input id="frameRange" placeholder="Frame (kosong = semua, mis. 1..120)" />
        </div>
      </div>
    </div>

    <div class="checks">
      <label><input type="checkbox" id="guardEnabled" checked /> Aktifkan Safety Guard (stop otomatis jika frame hitam / macet)</label>
      <label><input type="checkbox" id="allowCpu" /> Izinkan fallback ke CPU jika GPU PC tidak mendukung</label>
    </div>

    <div class="row" style="margin-top:16px; flex-wrap:wrap;">
      <button id="btnLocal" class="btn btn-primary" type="button" onclick="startLocal()">Render di PC Ini (Lokal)</button>
      <button id="btnColab" class="btn btn-blue" type="button" onclick="prepColab()">Kirim ke Google Colab GPU (1 Klik)</button>
      <button id="btnStop" class="btn btn-danger hidden" type="button" onclick="stopLocal()">Stop Render</button>
    </div>
  </div>

  <div id="colabBox" class="card hidden">
    <div class="row" style="justify-content:space-between;">
      <strong>Siap Jalankan di Google Colab GPU</strong>
      <a id="colabOpenLink" class="btn btn-blue" target="_blank" rel="noopener" style="text-decoration:none;">Buka Google Colab 1-Klik</a>
    </div>
    <p class="muted" style="margin:8px 0;">Salin isian di bawah ke form sel Colab, pilih GPU <strong>G4 / L4 / T4</strong>, lalu klik Play &amp; Allow.</p>
    <div id="colabWarn" class="warn hidden"></div>
    <pre id="colabFields"></pre>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;">
      <strong>2. Progress &amp; Log Live</strong>
      <span id="statusText" class="muted">Siap</span>
    </div>
    <div class="progress-bar"><div id="progressFill" class="progress-fill"></div></div>
    <div id="progressMeta" class="muted">Belum ada render berjalan.</div>
    <pre id="logBox">(Log render akan muncul di sini)</pre>
  </div>
</div>

<script>
let pollTimer = null;

function toggleQueueMode() {
  const q = document.getElementById('queueToggle').checked;
  document.getElementById('singleBox').classList.toggle('hidden', q);
  document.getElementById('queueBox').classList.toggle('hidden', !q);
}

async function loadDoctor() {
  const res = await fetch('/api/doctor');
  const d = await res.json();
  const bl = (d.blenders && d.blenders.length) ? ('Blender ' + d.blenders[0].version) : 'No Local Blender';
  document.getElementById('envBadge').textContent = `${d.gpu.gpu_name} | ${bl} | ${d.ffmpeg ? 'FFmpeg OK' : 'No FFmpeg'}`;
  const warnBox = document.getElementById('envWarn');
  if (d.notes && d.notes.length) {
    warnBox.textContent = d.notes.join(' ');
    warnBox.classList.remove('hidden');
  } else {
    warnBox.classList.add('hidden');
  }
}

async function pickFile() {
  const res = await fetch('/api/pick-file', {method: 'POST'});
  const d = await res.json();
  if (d.path) document.getElementById('inputPath').value = d.path;
}

async function pickFolder() {
  const res = await fetch('/api/pick-folder', {method: 'POST'});
  const d = await res.json();
  if (d.path) document.getElementById('outputPath').value = d.path;
}

function getPayload() {
  const qMode = document.getElementById('queueToggle').checked;
  return {
    queue_mode: qMode,
    input: document.getElementById('inputPath').value,
    output: document.getElementById('outputPath').value,
    label: document.getElementById('jobLabel').value,
    queue_text: qMode ? document.getElementById('queueText').value : '',
    preset: document.getElementById('preset').value,
    camera_mode: document.getElementById('cameraMode').value,
    frame_range: document.getElementById('frameRange').value,
    guard_enabled: document.getElementById('guardEnabled').checked,
    allow_cpu: document.getElementById('allowCpu').checked,
  };
}

async function prepColab() {
  const res = await fetch('/api/colab-config', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(getPayload())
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
    'INPUT_BLEND     = ' + d.INPUT_BLEND,
    'OUTPUT_FOLDER   = ' + d.OUTPUT_FOLDER,
    'JOB_LABEL       = ' + d.JOB_LABEL,
    'QUALITY_PRESET  = ' + d.QUALITY_PRESET,
    'CAMERA_MODE     = ' + d.CAMERA_MODE,
    'FRAME_RANGE     = ' + d.FRAME_RANGE,
  ];
  if (d.MULTI_JOB_QUEUE) lines.push('MULTI_JOB_QUEUE =\n' + d.MULTI_JOB_QUEUE);
  document.getElementById('colabFields').textContent = lines.join('\n');
}

async function startLocal() {
  const res = await fetch('/api/start-local', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(getPayload())
  });
  const d = await res.json();
  if (!res.ok) { alert(d.error || 'Gagal memulai render'); return; }
  pollStatus();
}

async function stopLocal() {
  await fetch('/api/stop', {method: 'POST'});
  pollStatus();
}

async function pollStatus() {
  const res = await fetch('/api/status');
  const s = await res.json();
  document.getElementById('statusText').textContent = s.state;
  document.getElementById('btnLocal').disabled = s.running;
  document.getElementById('btnStop').classList.toggle('hidden', !s.running);
  const pct = s.total_frames > 0 ? Math.min(100, Math.round(100 * s.done_frames / s.total_frames)) : 0;
  document.getElementById('progressFill').style.width = pct + '%';
  document.getElementById('progressMeta').textContent = s.running || s.done_frames > 0
    ? `Job: ${s.current_job || '-'} | Frame ${s.done_frames}/${s.total_frames} (${pct}%) | Last ${s.last_sec.toFixed(1)}s | ETA ${s.eta_min.toFixed(1)}m`
    : (s.last_error || 'Siap.');
  const lb = document.getElementById('logBox');
  lb.textContent = (s.logs && s.logs.length) ? s.logs.join('\n') : '(Belum ada log)';
  lb.scrollTop = lb.scrollHeight;
  if (s.running && !pollTimer) {
    pollTimer = setInterval(pollStatus, 1500);
  } else if (!s.running && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

loadDoctor();
pollStatus();
</script>
</body>
</html>
"""


class StudioState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.state = "IDLE"
        self.current_job = ""
        self.done_frames = 0
        self.total_frames = 0
        self.last_sec = 0.0
        self.eta_min = 0.0
        self.last_error = ""
        self.logs: Deque[str] = deque(maxlen=250)
        self.cancel_event = threading.Event()

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "version": __version__,
                "colab_url": COLAB_NOTEBOOK_URL,
                "running": self.running,
                "state": self.state,
                "current_job": self.current_job,
                "done_frames": self.done_frames,
                "total_frames": self.total_frames,
                "last_sec": self.last_sec,
                "eta_min": self.eta_min,
                "last_error": self.last_error,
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
                self.last_sec = float(ev.get("last_sec", 0.0))
                self.eta_min = float(ev.get("eta_min", 0.0))


def _pick_via_subprocess(mode: str) -> str:
    code = (
        "import tkinter as tk; from tkinter import filedialog; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        + (
            "p = filedialog.askopenfilename(title='Pilih File Blender (.blend)', filetypes=[('Blender', '*.blend'), ('All', '*.*')]); "
            if mode == "file"
            else "p = filedialog.askdirectory(title='Pilih Folder Tujuan Render'); "
        )
        + "print(p or '')"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    return (res.stdout or "").strip()


def _parse_jobs_from_payload(data: Dict[str, Any]) -> List[JobSpec]:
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


def create_server(port: int = 8765) -> ThreadingHTTPServer:
    state = StudioState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # quiet stdout
            return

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
            if self.path == "/" or self.path.startswith("/?"):
                raw = _HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif self.path == "/api/doctor":
                self._send_json(run_doctor())
            elif self.path == "/api/status":
                self._send_json(state.snapshot())
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if self.path == "/api/pick-file":
                try:
                    self._send_json({"path": _pick_via_subprocess("file")})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            elif self.path == "/api/pick-folder":
                try:
                    self._send_json({"path": _pick_via_subprocess("folder")})
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            elif self.path == "/api/colab-config":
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
                    )
                    self._send_json(info)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            elif self.path == "/api/start-local":
                with state.lock:
                    if state.running:
                        self._send_json({"error": "Sudah ada render yang berjalan."}, HTTPStatus.CONFLICT)
                        return
                try:
                    data = self._read_json()
                    jobs = _parse_jobs_from_payload(data)
                except Exception as e:
                    self._send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
                    return

                with state.lock:
                    state.running = True
                    state.state = "RUNNING"
                    state.last_error = ""
                    state.logs.clear()
                    state.cancel_event.clear()

                def _worker() -> None:
                    try:
                        run_queue(jobs, backend="local", cancel_event=state.cancel_event, event_cb=state.on_event)
                        with state.lock:
                            state.state = "DONE"
                    except CancelledByUser:
                        with state.lock:
                            state.state = "STOPPED"
                            state.logs.append("Render dihentikan oleh user.")
                    except Exception as err:
                        with state.lock:
                            state.state = "ERROR"
                            state.last_error = str(err)
                            state.logs.append(f"ERROR: {err}")
                    finally:
                        with state.lock:
                            state.running = False

                threading.Thread(target=_worker, daemon=True).start()
                self._send_json({"ok": True, "jobs": len(jobs)})
            elif self.path == "/api/stop":
                state.cancel_event.set()
                self._send_json({"ok": True})
            else:
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    try:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def serve_ui(port: int = 8765, open_browser: bool = True) -> None:
    server = create_server(port=port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"
    print(f"Blender Render Studio UI aktif di: {url}", flush=True)
    print("Tekan Ctrl+C untuk menutup server.", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMenutup Blender Render Studio UI...", flush=True)
    finally:
        server.server_close()

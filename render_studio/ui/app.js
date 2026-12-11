/* rak-render v5.0.1 Frontend Controller (Swiss Workbench) */
'use strict';

const COLOR_TAGS = ['', '#1D5EFF', '#116E43', '#D97706', '#C62828', '#6D28D9', '#0F766E'];

const appState = {
  jobs: [],
  expandedIds: new Set(),
  openPaletteId: null,
  editingId: null,
  dragSrcIdx: null,
  executionMode: 'local',
  theme: 'light',
  blenders: [],
  defaultBlenderBin: '',
  globalPythonScript: '',
  previewByJob: {},
  lastPreviewTs: 0,
  bridge: { active: false, dir: '', settings: {}, roots: [], progress: { jobs: [] } },
  status: { running: false, paused: false, state: 'IDLE', done_frames: 0, total_frames: 0, eta_min: 0, logs: [], current_job: '', desktop_mode: false, schedule: {} },
  lan: { enabled: false, url: '', port: 8766, pin: '', read_only: false, is_lan_client: false },
  updateCheckShown: false,
  pairPollTimer: null,
  queueSaveTimer: null,
  wasRunning: false,
  statusFailCount: 0,
};

function $(id) { return document.getElementById(id); }
function hideEl(id) { const el = $(id); if (el) el.classList.add('hidden'); }
function showEl(id) { const el = $(id); if (el) el.classList.remove('hidden'); }

function escHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function showToast(msg, ms = 3200) {
  const t = $('toast');
  if (!t) return;
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(showToast._tid);
  showToast._tid = setTimeout(() => t.classList.add('hidden'), ms);
}

function playDoneChime(ok = true) {
  const chk = $('chkSoundAlerts');
  if (chk && !chk.checked) return;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const notes = ok ? [523.25, 659.25, 783.99] : [330, 261.63];
    notes.forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.06, ctx.currentTime + i * 0.11);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.11 + 0.22);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ctx.currentTime + i * 0.11);
      osc.stop(ctx.currentTime + i * 0.11 + 0.24);
    });
  } catch (_) {}
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch (_) { data = { error: text }; }
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

let _splashDone = false;

function setSplashProgress(pct, msg) {
  const sp = $('startupSplash');
  if (!sp || _splashDone) return;
  const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
  const fill = $('splashBarFill');
  if (fill) fill.style.width = `${clamped}%`;
  const pctEl = $('splashPct');
  if (pctEl) pctEl.textContent = `${Math.round(clamped)}%`;
  const msgEl = $('splashMsg');
  if (msgEl && msg) msgEl.textContent = msg;
}

function dismissSplash(immediate = false) {
  if (_splashDone) return;
  _splashDone = true;
  const sp = $('startupSplash');
  if (!sp) return;
  if (immediate) {
    sp.classList.add('hidden');
    return;
  }
  setSplashProgress(100, 'Workbench ready');
  sp.classList.add('fade-out');
  setTimeout(() => sp.classList.add('hidden'), 240);
}

function toggleMobileSidebar(force) {
  const sb = $('wbSidebar');
  const bd = $('wbSidebarBackdrop');
  if (!sb || !bd) return;
  const next = typeof force === 'boolean' ? force : !sb.classList.contains('open');
  sb.classList.toggle('open', next);
  bd.classList.toggle('hidden', !next);
}

function _desktopApi() {
  return (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
}

function _syncMaxIcon(isMax) {
  document.body.classList.toggle('is-maximized', Boolean(isMax));
  const ic = $('winMaxIcon');
  if (ic) {
    ic.innerHTML = isMax ? '<use href="#ic-win-restore"/>' : '<use href="#ic-win-max"/>';
  }
  const btn = $('btnWinMax');
  if (btn) btn.title = isMax ? 'Restore' : 'Maximize';
}

function initDesktopChrome() {
  const api = _desktopApi();
  if (!api || typeof api.minimize !== 'function') return false;
  document.body.classList.add('is-desktop-frameless');
  if (typeof api.get_maximized_state === 'function') {
    Promise.resolve(api.get_maximized_state())
      .then((res) => { if (res) _syncMaxIcon(res.maximized); })
      .catch(() => {});
  }
  return true;
}

function scheduleDesktopChromeRetry(attempts = 10) {
  if (initDesktopChrome() || attempts <= 0) return;
  setTimeout(() => scheduleDesktopChromeRetry(attempts - 1), 200);
}

window.addEventListener('pywebviewready', initDesktopChrome);

function windowMinimize() {
  const api = _desktopApi();
  if (api && api.minimize) api.minimize();
}

function windowToggleMaximize(ev) {
  if (ev && ev.target && ev.target.closest('button, input, select, a, .titlebar-right')) return;
  const api = _desktopApi();
  if (api && api.toggle_maximize) {
    Promise.resolve(api.toggle_maximize())
      .then((res) => { if (res) _syncMaxIcon(res.maximized); })
      .catch(() => {});
  }
}

function windowClose() {
  const api = _desktopApi();
  if (api && api.close) api.close();
}

function windowStartDrag(ev) {
  if (!ev || ev.button !== 0) return;
  if (ev.target && ev.target.closest('button, input, select, a, .titlebar-right')) return;
  const api = _desktopApi();
  if (api && api.start_drag) {
    Promise.resolve(api.start_drag())
      .then((res) => { if (res && res.started) _syncMaxIcon(res.maximized); })
      .catch(() => {});
  }
}

function startWindowResize(edge) {
  const api = _desktopApi();
  if (api && api.start_resize) {
    api.start_resize(edge);
  }
}

/* ==================== Theme & Modes ==================== */
function applyTheme(theme) {
  appState.theme = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', appState.theme);
  const bl = $('btnThemeLight');
  const bd = $('btnThemeDark');
  if (bl) bl.classList.toggle('active', appState.theme === 'light');
  if (bd) bd.classList.toggle('active', appState.theme === 'dark');
}

async function setTheme(theme) {
  const next = theme === 'dark' ? 'dark' : 'light';
  if (appState.theme === next) return;
  applyTheme(next);
  try { await apiJson('/api/settings', { method: 'POST', body: JSON.stringify({ theme: next }) }); } catch (_) {}
}

async function toggleTheme() {
  return setTheme(appState.theme === 'dark' ? 'light' : 'dark');
}

async function setExecutionMode(mode, persist = true) {
  appState.executionMode = mode === 'colab' ? 'colab' : 'local';
  const isLocal = appState.executionMode === 'local';

  $('tabLocal').classList.toggle('active', isLocal);
  $('tabLocal').setAttribute('aria-selected', String(isLocal));
  $('tabColab').classList.toggle('active', !isLocal);
  $('tabColab').setAttribute('aria-selected', String(!isLocal));

  $('localTargetBody').classList.toggle('hidden', !isLocal);
  $('colabTargetBody').classList.toggle('hidden', isLocal);
  $('btnAddonStatus').classList.toggle('hidden', !isLocal);

  updateTargetCardAttention();
  updatePrimaryActionButton();

  if (persist) {
    try { await apiJson('/api/settings', { method: 'POST', body: JSON.stringify({ execution_mode: appState.executionMode }) }); } catch (_) {}
  }
}

function updateTargetCardAttention() {
  const btn = $('btnAddonStatus');
  if (!btn) return;
  if (appState.executionMode === 'local') {
    const hasExisting = appState.blenders.some((b) => b.exists);
    if (!hasExisting) btn.classList.add('warn');
  }
}

function updatePrimaryActionButton() {
  const st = appState.status;
  const runCtrl = $('runningControls');
  const startBtn = $('btnPrimaryStart');
  const startTxt = $('primaryStartText');
  const startIcon = $('primaryStartIcon');

  if (st.running) {
    runCtrl.classList.remove('hidden');
    startBtn.classList.add('hidden');
    const pBtn = $('btnPauseResume');
    pBtn.innerHTML = st.paused
      ? '<svg class="ic ic-sm"><use href="#ic-play"/></svg><span>Resume</span>'
      : '<svg class="ic ic-sm"><use href="#ic-pause"/></svg><span>Pause</span>';
  } else {
    runCtrl.classList.add('hidden');
    startBtn.classList.remove('hidden');
    if (appState.executionMode === 'local') {
      startTxt.textContent = 'Start Render';
      startIcon.innerHTML = '<use href="#ic-play"/>';
    } else {
      startTxt.textContent = 'Send & Open Colab';
      startIcon.innerHTML = '<use href="#ic-cloud"/>';
    }
  }
}

/* ==================== Blender Manager ==================== */
async function refreshBlenders() {
  try {
    const res = await apiJson('/api/blenders');
    appState.blenders = res.blenders || [];
    appState.defaultBlenderBin = res.default_blender_bin || '';
    const sel = $('blenderSelect');
    sel.innerHTML = '';

    const valid = appState.blenders;
    if (!valid.length) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = 'No local Blender detected (add executable or switch to Colab GPU)';
      sel.appendChild(opt);
      $('blenderHintText').textContent = 'Click + to locate blender.exe, or switch 1-click to Colab GPU.';
      updateAddonBadge(false, 0);
    } else {
      const autoOpt = document.createElement('option');
      autoOpt.value = '';
      autoOpt.textContent = `Auto (${valid[0].version})`;
      sel.appendChild(autoOpt);
      valid.forEach((b) => {
        const opt = document.createElement('option');
        opt.value = b.path;
        opt.textContent = `Blender ${b.version}${b.is_custom ? ' *' : ''}${b.exists ? '' : ' [Missing]'}`;
        sel.appendChild(opt);
      });
      sel.value = appState.defaultBlenderBin;
      $('blenderHintText').textContent = `Detected ${valid.length} install(s). Matches each .blend file.`;
      const allAddon = valid.every((b) => !b.exists || b.addon_installed);
      const someAddon = valid.some((b) => b.addon_installed);
      updateAddonBadge(allAddon || someAddon, valid.filter((b) => b.addon_installed).length);
    }
    updateTargetCardAttention();
  } catch (err) {
    console.warn('refreshBlenders:', err);
  }
}

function updateAddonBadge(installed, count) {
  const dot = $('addonDot');
  const lbl = $('addonLabel');
  const btn = $('btnAddonStatus');
  if (installed) {
    dot.className = 'dot ok';
    lbl.textContent = count > 1 ? `Blender Add-on Ready (${count})` : 'Blender Add-on Ready';
    btn.className = 'addon-status-pill';
  } else {
    dot.className = 'dot warn';
    lbl.textContent = 'Install Blender Add-on';
    btn.className = 'addon-status-pill warn';
  }
}

async function onDefaultBlenderChange() {
  const val = $('blenderSelect').value;
  appState.defaultBlenderBin = val;
  try { await apiJson('/api/settings', { method: 'POST', body: JSON.stringify({ default_blender_bin: val }) }); } catch (_) {}
}

async function addCustomBlender() {
  try {
    const picked = await apiJson('/api/pick-file', {
      method: 'POST',
      body: JSON.stringify({ title: 'Select blender.exe', kind: 'exe' }),
    });
    const fp = (picked.path || '').trim();
    if (!fp) return;
    const res = await apiJson('/api/blenders/add', { method: 'POST', body: JSON.stringify({ path: fp }) });
    showToast(`Added Blender ${res.added.version}`);
    await refreshBlenders();
  } catch (err) {
    showToast(`Failed to add Blender: ${err.message}`, 4200);
  }
}

async function editSelectedBlender() {
  const cur = $('blenderSelect').value;
  try {
    const picked = await apiJson('/api/pick-file', {
      method: 'POST',
      body: JSON.stringify({ title: 'Select replacement blender.exe', kind: 'exe' }),
    });
    const fp = (picked.path || '').trim();
    if (!fp) return;
    if (cur && appState.blenders.some((b) => b.path === cur && b.is_custom)) {
      await apiJson('/api/blenders/remove', { method: 'POST', body: JSON.stringify({ path: cur }) }).catch(() => {});
    }
    const res = await apiJson('/api/blenders/add', { method: 'POST', body: JSON.stringify({ path: fp }) });
    appState.defaultBlenderBin = fp;
    await apiJson('/api/settings', { method: 'POST', body: JSON.stringify({ default_blender_bin: fp }) }).catch(() => {});
    showToast(`Selected Blender ${res.added.version}`);
    await refreshBlenders();
  } catch (err) {
    showToast(`Could not update Blender path: ${err.message}`, 4200);
  }
}

async function removeSelectedBlender() {
  const val = $('blenderSelect').value;
  if (!val) { showToast('Select a specific custom Blender entry first.'); return; }
  try {
    await apiJson('/api/blenders/remove', { method: 'POST', body: JSON.stringify({ path: val }) });
    await refreshBlenders();
    showToast('Removed Blender entry from list.');
  } catch (err) {
    showToast(err.message, 3800);
  }
}

async function installBlenderAddon() {
  try {
    const res = await apiJson('/api/install-addon', { method: 'POST', body: JSON.stringify({}) });
    $('addonSuccessMsg').textContent = res.message || 'Add-on installed cleanly.';
    openModal('modalAddonSuccess');
    await refreshBlenders();
  } catch (err) {
    showToast(err.message, 4500);
  }
}

/* ==================== Jobs, Drag & Drop, Inspection ==================== */
function makeEmptyJob(overrides = {}) {
  const id = 'job_' + Math.random().toString(36).slice(2, 10);
  return {
    id,
    label: overrides.label || 'UntitledJob',
    input: overrides.input || '',
    output: overrides.output || '',
    preset: overrides.preset || 'opsi_a_studio',
    camera_mode: overrides.camera_mode || 'auto',
    camera_name: overrides.camera_name || '',
    frame_start: overrides.frame_start ?? null,
    frame_end: overrides.frame_end ?? null,
    frame_step: overrides.frame_step ?? 1,
    resolution_x: overrides.resolution_x ?? null,
    resolution_y: overrides.resolution_y ?? null,
    resolution_scale: overrides.resolution_scale ?? 100,
    custom_samples: overrides.custom_samples ?? null,
    scene_name: overrides.scene_name || '',
    render_engine: overrides.render_engine || '',
    view_layer: overrides.view_layer || '',
    blender_bin: overrides.blender_bin || '',
    python_script: overrides.python_script || '',
    color_tag: overrides.color_tag || '',
    enabled: overrides.enabled !== false,
    allow_cpu: Boolean(overrides.allow_cpu),
    guard_enabled: overrides.guard_enabled !== false,
    max_crash_retries: overrides.max_crash_retries ?? 2,
    on_job_error: overrides.on_job_error || 'skip',
    inspect: overrides.inspect || null,
    inspecting: false,
    inspectError: '',
  };
}

function defaultOutputForBlend(blendPath) {
  if (!blendPath) return '';
  const sep = blendPath.includes('\\') ? '\\' : '/';
  const idx = Math.max(blendPath.lastIndexOf('\\'), blendPath.lastIndexOf('/'));
  const dir = idx > 0 ? blendPath.slice(0, idx) : '';
  const base = blendPath.slice(idx + 1).replace(/\.blend$/i, '');
  return dir ? `${dir}${sep}RENDER_${base}` : `RENDER_${base}`;
}

async function addBlendPaths(paths) {
  const valid = (paths || []).filter((p) => p && /\.blend$/i.test(p.trim()));
  if (!valid.length) return;
  for (const p of valid) {
    const clean = p.trim();
    const baseName = clean.split(/[\\/]/).pop().replace(/\.blend$/i, '') || 'RenderJob';
    const job = makeEmptyJob({
      label: baseName,
      input: clean,
      output: defaultOutputForBlend(clean),
      inspecting: true,
    });
    appState.jobs.push(job);
    renderQueue();
    await inspectJob(job, false);
  }
  scheduleQueueSave();
}

async function inspectJob(job, forceReload = false) {
  const inp = (job.input || '').trim();
  if (!inp || /^https?:\/\//i.test(inp)) {
    job.inspecting = false;
    renderQueue();
    return;
  }
  job.inspecting = true;
  job.inspectError = '';
  renderQueue();
  try {
    const data = await apiJson('/api/inspect-blend', {
      method: 'POST',
      body: JSON.stringify({
        path: inp,
        blender_bin: job.blender_bin || appState.defaultBlenderBin || '',
        scene_name: job.scene_name || '',
        force_reload: Boolean(forceReload),
      }),
    });
    job.inspect = data;
    job.inspecting = false;
    if (!job.scene_name && data.scene_name) job.scene_name = data.scene_name;
    if (forceReload || job.frame_start === null) job.frame_start = data.frame_start;
    if (forceReload || job.frame_end === null) job.frame_end = data.frame_end;
    if (forceReload || !job.frame_step) job.frame_step = data.frame_step || 1;
    if (forceReload || !job.resolution_x) job.resolution_x = data.resolution_x;
    if (forceReload || !job.resolution_y) job.resolution_y = data.resolution_y;
    if (forceReload || !job.resolution_scale) job.resolution_scale = data.resolution_percentage || 100;
    if (!job.render_engine && data.render_engine) job.render_engine = data.render_engine;
    if (job.camera_name === '' && data.cameras && data.cameras.length) {
      const act = data.cameras.find((c) => c.is_active) || data.cameras[0];
      if (act && data.cameras.length === 1) job.camera_name = act.name;
    }
    setTicker(`Inspected ${job.label}: ${data.frame_start}..${data.frame_end} (${data.resolution_x}x${data.resolution_y})`, 'ok');
  } catch (err) {
    job.inspecting = false;
    job.inspectError = err.message;
    setTicker(`Inspect failed for ${job.label}: ${err.message}`, 'warn');
  }
  renderQueue();
  scheduleQueueSave();
}

window.__onNativeDrop = function (paths) {
  addBlendPaths(paths);
};

function onStageDragOver(e) {
  e.preventDefault();
  $('queueStage').classList.add('drag-over');
}
function onStageDragLeave(e) {
  if (!e.currentTarget.contains(e.relatedTarget)) $('queueStage').classList.remove('drag-over');
}
function onStageDrop(e) {
  e.preventDefault();
  $('queueStage').classList.remove('drag-over');
  const files = e.dataTransfer && e.dataTransfer.files;
  if (!files || !files.length) return;
  const paths = [];
  for (const f of files) {
    if (f.path) paths.push(f.path);
  }
  if (paths.length) {
    addBlendPaths(paths);
  } else if (!_desktopApi()) {
    showToast('Tip: Use Browse .blend or Desktop window drop to read full local file paths.');
  }
}

async function addLocalBlendJob() {
  try {
    const res = await apiJson('/api/pick-file', {
      method: 'POST',
      body: JSON.stringify({ title: 'Select Blender File (.blend)', kind: 'blend' }),
    });
    if (res.path) await addBlendPaths([res.path]);
  } catch (err) {
    showToast(err.message, 3500);
  }
}

function addEmptyOrDriveJob() {
  const job = makeEmptyJob({ label: `DriveJob_${appState.jobs.length + 1}` });
  appState.jobs.push(job);
  renderQueue();
  openJobDataModal(job.id);
}

async function importBlendFolder() {
  try {
    const res = await apiJson('/api/scan-folder', { method: 'POST', body: '{}' });
    if (!res.files || !res.files.length) {
      if (res.folder) showToast('No .blend files found in the selected folder.');
      return;
    }
    await addBlendPaths(res.files);
    showToast(`Imported ${res.files.length} .blend file(s).`);
  } catch (err) {
    showToast(err.message, 3500);
  }
}

function computeJobFrameCount(j) {
  const fs = j.frame_start ?? j.inspect?.frame_start;
  const fe = j.frame_end ?? j.inspect?.frame_end;
  if (fs == null || fe == null || fe < fs) return 0;
  const step = Math.max(1, Number(j.frame_step || 1));
  return Math.floor((Number(fe) - Number(fs)) / step) + 1;
}

function getJobWarnings(j) {
  const w = [];
  if (!(j.input || '').trim()) w.push('Input .blend or Google Drive link is missing.');
  if (!(j.output || '').trim()) w.push('Output folder is missing.');
  if (j.inspectError) w.push(j.inspectError);
  if (j.inspect && Array.isArray(j.inspect.warnings)) {
    j.inspect.warnings.forEach((msg) => w.push(msg));
  }
  return w;
}

function findBridgeJobReport(j) {
  const bJobs = (appState.bridge.progress && appState.bridge.progress.jobs) || [];
  const safeLbl = (j.label || '').replace(/[^A-Za-z0-9._-]+/g, '_');
  return bJobs.find((b) => b.label === j.label || b.label === safeLbl);
}

function clearJobSearch() {
  const inp = $('searchJobs');
  if (inp) inp.value = '';
  renderQueue();
}

function renderQueue() {
  const query = ($('searchJobs').value || '').trim().toLowerCase();
  const visible = appState.jobs.filter((j) => {
    if (!query) return true;
    return (j.label || '').toLowerCase().includes(query)
      || (j.input || '').toLowerCase().includes(query)
      || (j.scene_name || '').toLowerCase().includes(query)
      || (j.camera_name || '').toLowerCase().includes(query);
  });

  const hasAny = appState.jobs.length > 0;
  const hasVisible = visible.length > 0;
  const searchEmpty = hasAny && !hasVisible;
  $('queueStage').classList.toggle('is-empty', !hasVisible);
  $('emptyDropzone').classList.toggle('hidden', hasAny);
  $('emptySearchState').classList.toggle('hidden', !searchEmpty);
  if (searchEmpty) $('emptySearchQuery').textContent = ($('searchJobs').value || '').trim();
  $('jobList').classList.toggle('hidden', !hasVisible);

  let enabledCount = 0;
  let totalFrames = 0;
  appState.jobs.forEach((j) => {
    if (j.enabled) {
      enabledCount += 1;
      totalFrames += computeJobFrameCount(j);
    }
  });
  $('statJobs').textContent = String(enabledCount);
  $('statFrames').textContent = String(totalFrames);

  const listEl = $('jobList');
  listEl.innerHTML = visible.map((j) => {
    const idx = appState.jobs.indexOf(j);
    const fs = j.frame_start ?? j.inspect?.frame_start ?? '-';
    const fe = j.frame_end ?? j.inspect?.frame_end ?? '-';
    const fCount = computeJobFrameCount(j);
    const eng = (j.render_engine || j.inspect?.render_engine || 'CYCLES').toUpperCase();
    const cam = j.camera_name || (j.camera_mode === 'auto' ? 'Auto Cam' : j.camera_mode);
    const rx = j.resolution_x || j.inspect?.resolution_x || 1920;
    const ry = j.resolution_y || j.inspect?.resolution_y || 1080;
    const scale = j.resolution_scale || 100;
    const warns = getJobWarnings(j);
    const expanded = appState.expandedIds.has(j.id);
    const bRep = findBridgeJobReport(j);

    const cardClasses = [
      'job-card',
      j.enabled ? 'enabled' : '',
      warns.length ? 'has-warn' : '',
      expanded ? 'expanded' : '',
    ].filter(Boolean).join(' ');

    const dotStyle = j.color_tag ? `--job-accent:${escHtml(j.color_tag)};` : (warns.length ? '--job-accent:var(--warn);' : '');
    const paletteOpen = appState.openPaletteId === j.id;
    const safeLbl = (j.label || '').replace(/[^A-Za-z0-9._-]+/g, '_');
    const thumbPath = (bRep && bRep.latest_preview_path) || appState.previewByJob[j.label] || appState.previewByJob[safeLbl] || '';

    let pct = 0;
    let progressTxt = '';
    if (bRep && appState.executionMode === 'colab') {
      const exp = Math.max(1, bRep.frames_expected || fCount || 1);
      pct = Math.min(100, Math.round((bRep.frames_synced / exp) * 100));
      progressTxt = bRep.all_complete ? 'Complete (moved cleanly)' : `${bRep.frames_synced}/${bRep.frames_expected || fCount} synced`;
    }

    const pathSummary = `${j.input || '(missing input)'} \u2192 ${(bRep && bRep.output_dir) || j.output || '(missing output)'}`;

    return `
      <div class="${cardClasses}" data-job-id="${escHtml(j.id)}" draggable="true"
           ondragstart="onJobDragStart(event, ${idx})" ondragover="onJobDragOver(event)" ondrop="onJobDrop(event, ${idx})">
        <div class="shot-main">
          <div class="shot-thumb${thumbPath ? '' : ' no-img'}" title="Drag shot card to reorder">
            ${thumbPath
              ? `<img class="shot-thumb-img" src="/api/preview/file?path=${encodeURIComponent(thumbPath)}" alt="" loading="lazy" />`
              : `<svg class="shot-thumb-placeholder"><use href="#ic-film"/></svg>`}
          </div>

          <div class="shot-info">
            <div class="shot-title-row">
              <span class="shot-dot" style="${dotStyle}"></span>
              <span class="shot-title" title="${escHtml(j.label)}">${escHtml(j.label)}</span>
              ${j.inspecting ? '<span class="shot-inspect-tag">Inspecting...</span>' : ''}
            </div>
            <div class="shot-path mono" title="${escHtml(pathSummary)}">${escHtml(pathSummary)}</div>
          </div>

          <div class="shot-right">
            <div class="shot-chips">
              ${warns.length ? `<button type="button" class="warn-pill-btn" onclick="toggleJobExpand('${escHtml(j.id)}', true)" title="${escHtml(warns.join(' | '))}">${warns.length} warn</button>` : ''}
              <span class="meta-chip" title="Frame range">${escHtml(fs)}&ndash;${escHtml(fe)} (${fCount}f)</span>
              <span class="meta-chip" title="Render engine">${escHtml(eng)}</span>
              <span class="meta-chip" title="Camera">${escHtml(cam)}</span>
              <span class="meta-chip" title="Resolution">${rx}&times;${ry}${scale !== 100 ? ` · ${scale}%` : ''}</span>
            </div>

            <div class="job-actions">
              <button type="button" class="btn-icon" onclick="togglePalette('${escHtml(j.id)}', event)" title="Color tag" aria-label="Color tag">
                <svg class="ic ic-sm"><use href="#ic-palette"/></svg>
              </button>
              <button type="button" class="btn-icon" onclick="openJobDataModal('${escHtml(j.id)}')" title="Edit Job Data" aria-label="Edit Job Data">
                <svg class="ic ic-sm"><use href="#ic-edit"/></svg>
              </button>
              <button type="button" class="btn-icon" onclick="openJobOutputFolder('${escHtml(j.id)}')" title="Open output folder" aria-label="Open output folder">
                <svg class="ic ic-sm"><use href="#ic-folder-open"/></svg>
              </button>
              <button type="button" class="btn-icon job-chevron" onclick="toggleJobExpand('${escHtml(j.id)}')" title="Toggle job details" aria-label="Expand job details">
                <svg class="ic ic-sm"><use href="#ic-chevron-down"/></svg>
              </button>
              <button type="button" class="btn-icon" onclick="removeJob('${escHtml(j.id)}')" title="Delete job" aria-label="Delete job">
                <svg class="ic ic-sm"><use href="#ic-trash"/></svg>
              </button>
              <label class="switch" title="Enable / Disable job">
                <input type="checkbox" ${j.enabled ? 'checked' : ''} onchange="toggleJobEnabled('${escHtml(j.id)}', this.checked)" />
                <span class="switch-track"></span>
              </label>
              ${paletteOpen ? `
                <div class="color-popover" onclick="event.stopPropagation()">
                  ${COLOR_TAGS.map((c) => `<button type="button" class="swatch" style="background:${c || 'var(--ink-muted)'}" onclick="setJobColor('${escHtml(j.id)}','${c}')" title="${c || 'Default color'}"></button>`).join('')}
                </div>` : ''}
            </div>
          </div>
        </div>

        ${expanded ? `
          <div class="job-expand">
            <div class="expand-paths">
              <div class="path-box">
                <span class="path-text" title="${escHtml(j.input)}">IN: ${escHtml(j.input || '(missing)')}</span>
                <button type="button" class="btn btn-sm" onclick="openJobDataModal('${escHtml(j.id)}')">Edit</button>
              </div>
              <div class="path-box">
                <span class="path-text" title="${escHtml(j.output)}">OUT: ${escHtml((bRep && bRep.output_dir) || j.output || '(missing)')}</span>
                <button type="button" class="btn btn-sm" onclick="openJobOutputFolder('${escHtml(j.id)}')">${bRep ? 'Open Live Output' : 'Open Folder'}</button>
              </div>
            </div>
            ${bRep ? `
              <div class="job-progress-wrap">
                <div class="job-progress-meta mono">
                  <span>Colab Bridge Sync: ${escHtml(progressTxt)}</span>
                  <span>${pct}%</span>
                </div>
                <div class="job-progress-bar"><div class="job-progress-fill" style="width:${pct}%"></div></div>
              </div>` : ''}
            ${warns.length ? `<div class="warn-list">${warns.map((w) => `
              <div class="warn-item"><svg class="ic ic-sm"><use href="#ic-alert"/></svg><span>${escHtml(w)}</span></div>`).join('')}</div>` : ''}
          </div>` : ''}
      </div>
    `;
  }).join('');
}

function toggleJobExpand(id, forceOpen = false) {
  if (forceOpen || !appState.expandedIds.has(id)) appState.expandedIds.add(id);
  else appState.expandedIds.delete(id);
  renderQueue();
}

function togglePalette(id, ev) {
  if (ev) ev.stopPropagation();
  appState.openPaletteId = appState.openPaletteId === id ? null : id;
  renderQueue();
}

function setJobColor(id, color) {
  const j = appState.jobs.find((x) => x.id === id);
  if (j) j.color_tag = color;
  appState.openPaletteId = null;
  renderQueue();
  scheduleQueueSave();
}

function toggleJobEnabled(id, checked) {
  const j = appState.jobs.find((x) => x.id === id);
  if (j) j.enabled = Boolean(checked);
  renderQueue();
  scheduleQueueSave();
}

function removeJob(id) {
  appState.jobs = appState.jobs.filter((x) => x.id !== id);
  appState.expandedIds.delete(id);
  renderQueue();
  scheduleQueueSave();
}

function onJobDragStart(e, idx) {
  appState.dragSrcIdx = idx;
  e.dataTransfer.effectAllowed = 'move';
}
function onJobDragOver(e) { e.preventDefault(); }
function onJobDrop(e, targetIdx) {
  e.preventDefault();
  e.stopPropagation();
  const src = appState.dragSrcIdx;
  appState.dragSrcIdx = null;
  if (src === null || src === targetIdx || src < 0 || targetIdx < 0) return;
  const [item] = appState.jobs.splice(src, 1);
  appState.jobs.splice(targetIdx, 0, item);
  renderQueue();
  scheduleQueueSave();
}

/* ==================== Modal Management & Job Data Modal (Controlled State — No Blur Reset!) ==================== */
function openModal(id) {
  showEl(id);
  if (id === 'modalReleaseNotes') loadReleaseNotes();
  if (id === 'modalLan') refreshLanModal();
  if (id === 'modalTelegram') loadNotifierModal();
}
function closeModal(id) {
  hideEl(id);
  if (id === 'modalTelegram' && appState.pairPollTimer) {
    clearInterval(appState.pairPollTimer);
    appState.pairPollTimer = null;
  }
}
function onBackdropClick(e, id) {
  if (e.target && e.target.id === id) closeModal(id);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('.modal-backdrop:not(.hidden)').forEach((m) => closeModal(m.id));
    if (appState.openPaletteId) { appState.openPaletteId = null; renderQueue(); }
  }
});

function openJobDataModal(id) {
  const j = appState.jobs.find((x) => x.id === id);
  if (!j) return;
  appState.editingId = id;

  $('jdInput').value = j.input || '';
  $('jdOutput').value = j.output || '';
  $('jdLabel').value = j.label || '';
  $('jdPythonScript').value = j.python_script || '';
  $('jdEngine').value = j.render_engine || '';
  $('jdPreset').value = j.preset || 'opsi_a_studio';
  $('jdGuardEnabled').checked = j.guard_enabled !== false;
  $('jdRetries').value = String(j.max_crash_retries ?? 2);
  $('jdOnError').value = j.on_job_error || 'skip';
  $('jdAllowCpu').checked = Boolean(j.allow_cpu);

  // Blender version selector
  const bSel = $('jdBlenderBin');
  bSel.innerHTML = `<option value="">None (use global setting)</option>`;
  appState.blenders.forEach((b) => {
    const o = document.createElement('option');
    o.value = b.path;
    o.textContent = `Blender ${b.version}${b.exists ? '' : ' [Missing]'}`;
    bSel.appendChild(o);
  });
  bSel.value = j.blender_bin || '';

  populateJdSceneAndDetails(j);

  // Controlled frame/res/samples inputs (NEVER re-overwritten on blur)
  $('jdFrameStart').value = j.frame_start != null ? String(j.frame_start) : '';
  $('jdFrameEnd').value = j.frame_end != null ? String(j.frame_end) : '';
  $('jdFrameStep').value = String(j.frame_step || 1);
  $('jdResX').value = j.resolution_x != null ? String(j.resolution_x) : '';
  $('jdResY').value = j.resolution_y != null ? String(j.resolution_y) : '';
  $('jdResScale').value = String(j.resolution_scale || 100);

  const hasSamples = j.custom_samples != null && Number(j.custom_samples) > 0;
  $('jdUseSamples').checked = hasSamples;
  $('jdSamples').disabled = !hasSamples;
  $('jdSamples').value = hasSamples ? String(j.custom_samples) : String(j.inspect?.cycles_samples || 128);

  const warns = getJobWarnings(j);
  $('jdWarnSummary').textContent = warns.length ? `${warns.length} warning(s) noted` : '';
  showEl('modalJobData');
}

function populateJdSceneAndDetails(j, selectedSceneOverride = null) {
  const ins = j.inspect;
  const scSel = $('jdScene');
  scSel.innerHTML = '';

  const scenes = (ins && ins.available_scenes && ins.available_scenes.length)
    ? ins.available_scenes
    : [j.scene_name || 'Scene'];
  scenes.forEach((nm) => {
    const o = document.createElement('option');
    o.value = nm;
    o.textContent = nm;
    scSel.appendChild(o);
  });
  const activeSc = selectedSceneOverride || j.scene_name || (ins && ins.scene_name) || scenes[0];
  scSel.value = activeSc;

  const scDetail = (ins && ins.scenes_detail && ins.scenes_detail[activeSc]) || ins;

  // View Layers
  const vlSel = $('jdViewLayer');
  vlSel.innerHTML = '';
  const vls = (scDetail && scDetail.view_layers && scDetail.view_layers.length) ? scDetail.view_layers : ['ViewLayer'];
  vls.forEach((v) => {
    const o = document.createElement('option');
    o.value = v;
    o.textContent = v;
    vlSel.appendChild(o);
  });
  const useVl = Boolean(j.view_layer);
  $('jdUseViewLayer').checked = useVl;
  vlSel.disabled = !useVl;
  vlSel.value = j.view_layer || (scDetail && scDetail.active_view_layer) || vls[0];

  // Cameras + Multi-Cam modes
  const camSel = $('jdCameraSelect');
  camSel.innerHTML = `
    <option value="mode:auto">Auto (Markers &rarr; Multi-Cam &rarr; Active)</option>
    <option value="mode:active_only">Active Camera Only</option>
    <option value="mode:all_cameras">All Renderable Cameras</option>
  `;
  const cams = (scDetail && scDetail.cameras) || [];
  cams.forEach((c) => {
    const o = document.createElement('option');
    o.value = `cam:${c.name}`;
    o.textContent = `Camera: ${c.name}${c.is_active ? ' (Active)' : ''}`;
    camSel.appendChild(o);
  });
  if (j.camera_name && !cams.some((c) => c.name === j.camera_name)) {
    const o = document.createElement('option');
    o.value = `cam:${j.camera_name}`;
    o.textContent = `Camera: ${j.camera_name}`;
    camSel.appendChild(o);
  }
  camSel.value = j.camera_name ? `cam:${j.camera_name}` : `mode:${j.camera_mode || 'auto'}`;

  if (ins && ins.inspected_via) {
    $('jdInspectStatus').textContent = ins.inspected_via === 'blender' ? `Blender ${ins.blend_version}` : `Header ${ins.blend_version}`;
    $('jdSceneMetaText').textContent = scDetail
      ? `Format: ${scDetail.file_format || 'PNG'} | Engine: ${scDetail.render_engine || '-'} | FPS: ${Math.round(scDetail.fps || 24)} | Compositor nodes: ${scDetail.compositor_node_count ?? '-'}`
      : `Blend header version ${ins.blend_version}`;
  } else {
    $('jdInspectStatus').textContent = 'Not inspected';
  }
}

function onJdSceneChange() {
  const j = appState.jobs.find((x) => x.id === appState.editingId);
  if (!j) return;
  const scName = $('jdScene').value;
  populateJdSceneAndDetails(j, scName);
  const scDetail = j.inspect && j.inspect.scenes_detail && j.inspect.scenes_detail[scName];
  if (scDetail) {
    $('jdFrameStart').value = String(scDetail.frame_start);
    $('jdFrameEnd').value = String(scDetail.frame_end);
    $('jdFrameStep').value = String(scDetail.frame_step || 1);
    $('jdResX').value = String(scDetail.resolution_x);
    $('jdResY').value = String(scDetail.resolution_y);
  }
}

function onJdToggleViewLayer() {
  $('jdViewLayer').disabled = !$('jdUseViewLayer').checked;
}
function onJdToggleSamples() {
  $('jdSamples').disabled = !$('jdUseSamples').checked;
}

async function pickPathInto(inputId, mode, triggerInspect) {
  try {
    const ep = mode === 'file' ? '/api/pick-file' : '/api/pick-folder';
    const payload = mode === 'file'
      ? { title: 'Select Blender File (.blend)', kind: 'blend' }
      : { title: 'Select Folder', kind: '' };
    const res = await apiJson(ep, { method: 'POST', body: JSON.stringify(payload) });
    if (res.path) {
      $(inputId).value = res.path;
      if (triggerInspect) await reloadEditingJobInspection();
    }
  } catch (err) {
    showToast(err.message, 3500);
  }
}

async function reloadEditingJobInspection() {
  const j = appState.jobs.find((x) => x.id === appState.editingId);
  if (!j) return;
  j.input = $('jdInput').value.trim();
  if (!j.output.trim() && j.input && !/^https?:\/\//i.test(j.input)) {
    j.output = defaultOutputForBlend(j.input);
    $('jdOutput').value = j.output;
  }
  j.blender_bin = $('jdBlenderBin').value;
  j.scene_name = $('jdScene').value;
  $('btnJdReload').disabled = true;
  await inspectJob(j, true);
  $('btnJdReload').disabled = false;
  openJobDataModal(j.id);
}

function openJobInputFolder() {
  const p = $('jdInput').value.trim();
  if (!p) return;
  const idx = Math.max(p.lastIndexOf('\\'), p.lastIndexOf('/'));
  const dir = idx > 0 ? p.slice(0, idx) : p;
  apiJson('/api/open-folder', { method: 'POST', body: JSON.stringify({ path: dir }) })
    .catch((err) => showToast(err.message, 3200));
}

function saveJobDataModal() {
  const j = appState.jobs.find((x) => x.id === appState.editingId);
  if (!j) return;

  j.input = $('jdInput').value.trim();
  j.output = $('jdOutput').value.trim();
  j.label = $('jdLabel').value.trim() || j.label;
  j.python_script = $('jdPythonScript').value.trim();
  j.blender_bin = $('jdBlenderBin').value;
  j.render_engine = $('jdEngine').value;
  j.scene_name = $('jdScene').value;
  j.preset = $('jdPreset').value;
  j.view_layer = $('jdUseViewLayer').checked ? $('jdViewLayer').value : '';

  const camVal = $('jdCameraSelect').value || 'mode:auto';
  if (camVal.startsWith('cam:')) {
    j.camera_name = camVal.slice(4);
    j.camera_mode = 'auto';
  } else {
    j.camera_name = '';
    j.camera_mode = camVal.slice(5) || 'auto';
  }

  const fsVal = $('jdFrameStart').value.trim();
  const feVal = $('jdFrameEnd').value.trim();
  const stVal = $('jdFrameStep').value.trim();
  j.frame_start = fsVal !== '' ? Number(fsVal) : null;
  j.frame_end = feVal !== '' ? Number(feVal) : null;
  j.frame_step = stVal !== '' ? Math.max(1, Number(stVal)) : 1;

  const rxVal = $('jdResX').value.trim();
  const ryVal = $('jdResY').value.trim();
  const rsVal = $('jdResScale').value.trim();
  j.resolution_x = rxVal !== '' ? Number(rxVal) : null;
  j.resolution_y = ryVal !== '' ? Number(ryVal) : null;
  j.resolution_scale = rsVal !== '' ? Math.max(10, Math.min(200, Number(rsVal))) : 100;

  const sampVal = $('jdSamples').value.trim();
  j.custom_samples = ($('jdUseSamples').checked && sampVal !== '' && Number(sampVal) > 0) ? Number(sampVal) : null;

  j.guard_enabled = $('jdGuardEnabled').checked;
  j.max_crash_retries = Math.max(0, Number($('jdRetries').value || 2));
  j.on_job_error = $('jdOnError').value || 'skip';
  j.allow_cpu = $('jdAllowCpu').checked;

  closeModal('modalJobData');
  renderQueue();
  scheduleQueueSave();
}

/* ==================== Execution: Local PC & Colab GPU ==================== */
function serializeJobForApi(j) {
  const frames = (j.frame_start != null && j.frame_end != null)
    ? (j.frame_start === j.frame_end ? String(j.frame_start) : `${j.frame_start}..${j.frame_end}`)
    : '';
  return {
    label: j.label,
    input: j.input,
    output: j.output,
    preset: j.preset,
    camera_mode: j.camera_mode,
    camera_name: j.camera_name,
    frames,
    frame_start: j.frame_start,
    frame_end: j.frame_end,
    frame_step: j.frame_step,
    resolution_x: j.resolution_x,
    resolution_y: j.resolution_y,
    resolution_scale: j.resolution_scale,
    custom_samples: j.custom_samples,
    scene_name: j.scene_name,
    render_engine: j.render_engine,
    view_layer: j.view_layer,
    blender_bin: j.blender_bin,
    python_script: j.python_script || appState.globalPythonScript || '',
    color_tag: j.color_tag,
    enabled: j.enabled,
    allow_cpu: j.allow_cpu,
    guard_enabled: j.guard_enabled,
    max_crash_retries: j.max_crash_retries,
    on_job_error: j.on_job_error,
  };
}

async function runPrimaryAction() {
  const active = appState.jobs.filter((j) => j.enabled);
  if (!active.length) {
    showToast('Add and enable at least one .blend job first.');
    return;
  }
  const missing = active.filter((j) => !j.input.trim() || !j.output.trim());
  if (missing.length) {
    showToast(`Job "${missing[0].label}" is missing an input or output path.`);
    openJobDataModal(missing[0].id);
    return;
  }

  const payload = {
    jobs: appState.jobs.map(serializeJobForApi),
    post_action: $('postActionSelect').value || 'none',
    open_browser: true,
  };

  if (appState.executionMode === 'local') {
    try {
      await apiJson('/api/start-local', { method: 'POST', body: JSON.stringify(payload) });
      setTicker('Starting local render queue...', 'ok');
      await pollStatusOnce();
    } catch (err) {
      showToast(err.message, 4500);
    }
  } else {
    try {
      setTicker('Staging queue to Google Drive Bridge...', 'ok');
      const res = await apiJson('/api/bridge/stage-and-open', { method: 'POST', body: JSON.stringify(payload) });
      setTicker(`Staged ${res.staged_count} job(s) to Bridge & opened Colab.`, 'ok');
      showToast(`${res.staged_count} job(s) staged! Click Play in Google Colab.`);
      await pollBridgeOnce();
    } catch (err) {
      showToast(err.message, 4500);
    }
  }
}

async function togglePauseResume() {
  const ep = appState.status.paused ? '/api/resume' : '/api/pause';
  try {
    await apiJson(ep, { method: 'POST', body: '{}' });
    await pollStatusOnce();
  } catch (err) { showToast(err.message); }
}

async function stopRender() {
  try {
    await apiJson('/api/stop', { method: 'POST', body: '{}' });
    setTicker('Stopping render safely...', 'warn');
    await pollStatusOnce();
  } catch (err) { showToast(err.message); }
}

/* ==================== Google Drive Auto-Bridge ==================== */
async function pollBridgeOnce() {
  try {
    const res = await apiJson('/api/bridge/status');
    appState.bridge = {
      active: Boolean(res.bridge_active),
      dir: res.bridge_dir || '',
      settings: res.settings || {},
      roots: res.detected_roots || [],
      progress: res.progress || { jobs: [] },
    };
    const sel = $('bridgeRootSelect');
    const prevVal = sel.value;
    sel.innerHTML = '';
    if (res.detected_roots && res.detected_roots.length) {
      res.detected_roots.forEach((r) => {
        const o = document.createElement('option');
        o.value = r.bridge_path;
        o.textContent = `${r.drive} (My Drive)${r.bridge_exists ? '' : ' [New]'}`;
        sel.appendChild(o);
      });
    } else {
      const o = document.createElement('option');
      o.value = '';
      o.textContent = 'No Google Drive Desktop mounted (Browse folder)';
      sel.appendChild(o);
    }
    if (res.bridge_dir && ![...sel.options].some((o) => o.value === res.bridge_dir)) {
      const o = document.createElement('option');
      o.value = res.bridge_dir;
      o.textContent = res.bridge_dir;
      sel.appendChild(o);
    }
    if (res.bridge_dir) sel.value = res.bridge_dir;
    else if (prevVal) sel.value = prevVal;

    $('bridgeAutoMirror').checked = res.settings?.auto_mirror_to_local !== false;
    $('bridgeStatusText').textContent = res.bridge_active ? `Active: ${res.bridge_dir}` : 'Bridge folder not enabled yet';
    updateTargetCardAttention();
    renderQueue();
  } catch (_) {}
}

async function pickBridgeFolder() {
  try {
    const res = await apiJson('/api/pick-folder', { method: 'POST', body: '{}' });
    if (res.path) {
      const sel = $('bridgeRootSelect');
      const o = document.createElement('option');
      o.value = res.path;
      o.textContent = res.path;
      sel.appendChild(o);
      sel.value = res.path;
      await saveBridgeConfig();
    }
  } catch (err) { showToast(err.message); }
}

async function saveBridgeConfig() {
  const root = $('bridgeRootSelect').value;
  if (!root) { showToast('Select or browse your Google Drive Desktop folder first.'); return; }
  try {
    await apiJson('/api/bridge/config', {
      method: 'POST',
      body: JSON.stringify({ bridge_root: root, auto_mirror_to_local: $('bridgeAutoMirror').checked }),
    });
    await pollBridgeOnce();
    showToast('Google Drive Bridge enabled.');
  } catch (err) { showToast(err.message, 4000); }
}

async function saveBridgeSettingsToggle() {
  try {
    await apiJson('/api/bridge/config', {
      method: 'POST',
      body: JSON.stringify({ auto_mirror_to_local: $('bridgeAutoMirror').checked }),
    });
  } catch (_) {}
}

function openJobOutputFolder(id) {
  const j = appState.jobs.find((x) => x.id === id);
  if (!j) return;
  const bRep = findBridgeJobReport(j);
  const target = (bRep && (bRep.output_dir || bRep.live_frames_dir)) || j.output;
  if (!target) { showToast('No output folder configured yet.'); return; }
  apiJson('/api/open-folder', { method: 'POST', body: JSON.stringify({ path: target }) })
    .catch((err) => showToast(err.message, 3200));
}

function openPrimaryOutputFolder() {
  const active = appState.jobs.find((j) => j.enabled) || appState.jobs[0];
  if (active) { openJobOutputFolder(active.id); return; }
  if (appState.bridge.dir) {
    apiJson('/api/open-folder', { method: 'POST', body: JSON.stringify({ path: appState.bridge.dir }) })
      .catch((err) => showToast(err.message, 3200));
  } else {
    showToast('Add a job first to open its output folder.');
  }
}

/* ==================== Queue Persistence & File Open/Save ==================== */
function scheduleQueueSave() {
  clearTimeout(appState.queueSaveTimer);
  appState.queueSaveTimer = setTimeout(async () => {
    try {
      await apiJson('/api/queue/state', {
        method: 'POST',
        body: JSON.stringify({
          queue_name: $('queueNameInput').value || 'New Queue',
          jobs: appState.jobs.map(serializeJobForApi),
        }),
      });
    } catch (_) {}
  }, 450);
}

$('queueNameInput')?.addEventListener('change', scheduleQueueSave);

function _triggerBlobDownload(blob, filename) {
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = objUrl;
  a.download = filename;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {
    a.remove();
    URL.revokeObjectURL(objUrl);
  }, 60000);
}

function loadQueueFile() { $('hiddenQueueFileInput').click(); }

function onQueueFileChosen(ev) {
  const f = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!f) return;
  const reader = new FileReader();
  reader.onload = async () => {
    const rawText = String(reader.result || '');
    try {
      let items = [];
      let queueName = '';
      try {
        const parsed = JSON.parse(rawText);
        items = Array.isArray(parsed) ? parsed : (parsed.jobs || []);
        queueName = parsed.queue_name || '';
      } catch (jsonErr) {
        const txtRes = await apiJson('/api/queue/parse-text', {
          method: 'POST',
          body: JSON.stringify({ text: rawText }),
        });
        items = txtRes.jobs || [];
        if (!items.length) throw jsonErr;
      }
      if (queueName) $('queueNameInput').value = queueName;
      appState.jobs = items.map((it) => makeEmptyJob(it));
      renderQueue();
      scheduleQueueSave();
      for (const j of appState.jobs) {
        if (j.input && !/^https?:\/\//i.test(j.input)) inspectJob(j, false);
      }
      showToast(`Loaded ${appState.jobs.length} job(s) from ${f.name}.`);
    } catch (err) {
      showToast(`Could not load queue file: ${err.message}`, 4200);
    }
  };
  reader.readAsText(f);
}

function saveQueueFile() {
  const name = ($('queueNameInput').value || 'rak_render_queue').replace(/[^A-Za-z0-9._-]+/g, '_');
  const doc = {
    schema: 'rak-render-queue-v4',
    queue_name: $('queueNameInput').value || 'New Queue',
    jobs: appState.jobs.map(serializeJobForApi),
  };
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
  _triggerBlobDownload(blob, `${name}.json`);
}

/* ==================== Console & Live Preview Switcher ==================== */
function setTicker(msg, kind = 'ok') {
  const el = $('outputTickerText');
  el.textContent = msg;
  el.className = 'output-msg' + (kind === 'warn' ? ' warn' : (kind === 'err' ? ' err' : ''));
}

async function openConsolePreviewModal() {
  openModal('modalConsole');
  await refreshPreviewFrames();
  renderLogsModal();
}

function renderLogsModal() {
  const box = $('consoleLogBox');
  const logs = appState.status.logs || [];
  box.textContent = logs.length ? logs.join('\n') : '(No log entries yet)';
  box.scrollTop = box.scrollHeight;
}

async function refreshShotThumbnails() {
  try {
    const res = await apiJson('/api/preview/frames');
    const nextMap = {};
    (res.frames || []).forEach((f) => {
      if (f.job && f.path && !nextMap[f.job]) {
        nextMap[f.job] = f.path;
      }
    });
    const prevKeys = Object.keys(appState.previewByJob);
    const nextKeys = Object.keys(nextMap);
    const changed = prevKeys.length !== nextKeys.length
      || nextKeys.some((k) => appState.previewByJob[k] !== nextMap[k]);
    appState.previewByJob = nextMap;
    if (changed && appState.jobs.length) renderQueue();
  } catch (_) {}
}

async function refreshPreviewFrames() {
  try {
    const res = await apiJson('/api/preview/frames');
    const sel = $('previewFrameSelect');
    const cur = sel.value;
    sel.innerHTML = '<option value="">Latest active preview frame</option>';
    (res.frames || []).forEach((f) => {
      const o = document.createElement('option');
      o.value = f.path;
      o.textContent = `${f.job} / ${f.unit} — ${f.name}`;
      sel.appendChild(o);
    });
    if (cur && [...sel.options].some((o) => o.value === cur)) sel.value = cur;
    onSelectPreviewFrame();
  } catch (_) {
    onSelectPreviewFrame();
  }
}

function onSelectPreviewFrame() {
  const selVal = $('previewFrameSelect').value;
  const img = $('previewImg');
  const empty = $('previewEmptyText');
  const meta = $('previewMetaText');
  const src = selVal
    ? `/api/preview/file?path=${encodeURIComponent(selVal)}&t=${Date.now()}`
    : `/api/preview-latest?t=${Date.now()}`;

  img.onload = () => { img.classList.remove('hidden'); empty.classList.add('hidden'); };
  img.onerror = () => { img.classList.add('hidden'); empty.classList.remove('hidden'); };
  img.src = src;
  meta.textContent = selVal || appState.status.preview_label || 'Latest rendered frame';
}

/* ==================== LAN Remote + QR Code ==================== */
async function refreshLanModal() {
  try {
    const res = await apiJson('/api/lan/status');
    updateLanHeader(res);
    $('lanEnabledSwitch').checked = Boolean(res.enabled);
    $('lanReadOnlySwitch').checked = Boolean(res.read_only);
    $('lanActiveBox').classList.toggle('hidden', !res.enabled);
    $('lanInactiveNote').classList.toggle('hidden', Boolean(res.enabled));
    if (res.enabled) {
      $('lanUrlText').textContent = res.url || '';
      $('lanPinText').textContent = res.pin || '----';
      const svgText = await (await fetch(`/api/lan/qr.svg?t=${Date.now()}`)).text();
      $('lanQrBox').innerHTML = svgText;
    }
  } catch (err) {
    showToast(err.message);
  }
}

function updateLanHeader(res) {
  appState.lan = res;
  const row = $('lanSidebarRow');
  const btn = $('btnLanHeader');
  const dot = $('lanStatusDot');
  const val = $('lanSidebarValue');
  const pill = $('lanUrlPill');
  if (res.is_lan_client) {
    if (row) row.classList.add('hidden');
    if (pill) pill.classList.add('hidden');
    return;
  }
  if (res.enabled && res.url) {
    if (btn) {
      btn.classList.add('active');
      btn.title = res.read_only ? `LAN Active (View-Only) · ${res.url}` : `LAN Active · ${res.url}`;
    }
    if (dot) { dot.className = 'dot ok'; }
    if (val) val.textContent = `On (${res.pin})`;
    if (pill) {
      pill.textContent = `${res.url.replace(/^https?:\/\//, '')} (${res.pin})`;
      pill.classList.remove('hidden');
    }
  } else {
    if (btn) {
      btn.classList.remove('active');
      btn.title = 'LAN Web Dashboard & QR Code';
    }
    if (dot) dot.classList.add('hidden');
    if (val) val.textContent = 'Off';
    if (pill) pill.classList.add('hidden');
  }
}

async function toggleLanFromModal() {
  try {
    const res = await apiJson('/api/lan/toggle', {
      method: 'POST',
      body: JSON.stringify({
        enabled: $('lanEnabledSwitch').checked,
        read_only: $('lanReadOnlySwitch').checked,
      }),
    });
    updateLanHeader(res);
    await refreshLanModal();
  } catch (err) {
    showToast(err.message, 3800);
  }
}

async function copyLanUrl() {
  if (!appState.lan.url) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(appState.lan.url);
      showToast('Copied LAN URL to clipboard.');
      return;
    }
  } catch (_) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = appState.lan.url;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    showToast('Copied LAN URL to clipboard.');
  } catch (_) {
    showToast('Copy failed — copy the LAN URL manually.', 3500);
  }
}

/* ==================== Telegram Bot & 1-Time PIN Pairing ==================== */
async function loadNotifierModal() {
  try {
    const cfg = await apiJson('/api/notifier');
    $('tgTokenInput').value = cfg.telegram_token || '';
    $('tgChatIdInput').value = cfg.telegram_chat_id || '';
    $('dcWebhookInput').value = cfg.discord_webhook || '';
    updateTelegramHeader(Boolean(cfg.telegram_token && cfg.telegram_chat_id));
  } catch (_) {}
}

function updateTelegramHeader(connected) {
  const btn = $('btnTelegramHeader');
  const dot = $('tgStatusDot');
  const val = $('tgSidebarValue');
  if (btn) {
    btn.classList.toggle('active', connected);
    btn.title = connected ? 'Telegram Bot Connected (24/7)' : 'Telegram Bot & Discord Remote';
  }
  if (dot) {
    dot.className = connected ? 'dot ok' : 'dot hidden';
  }
  if (val) val.textContent = connected ? 'Connected' : 'Configure';
}

async function saveNotifierSettings() {
  try {
    const payload = {
      telegram_token: $('tgTokenInput').value.trim(),
      telegram_chat_id: $('tgChatIdInput').value.trim(),
      discord_webhook: $('dcWebhookInput').value.trim(),
    };
    const saved = await apiJson('/api/notifier', { method: 'POST', body: JSON.stringify(payload) });
    updateTelegramHeader(Boolean(saved.telegram_token && saved.telegram_chat_id));
    showToast('Telegram & Discord saved and live immediately.');
  } catch (err) {
    showToast(err.message, 4000);
  }
}

async function generateTelegramPin() {
  const tok = $('tgTokenInput').value.trim();
  if (!tok) { showToast('Paste your Telegram Bot Token first.'); return; }
  try {
    const res = await apiJson('/api/telegram/pair', { method: 'POST', body: JSON.stringify({ telegram_token: tok }) });
    const pin = res.pin;
    $('tgPairPinBadge').textContent = pin;
    $('tgPairPinBadge').classList.remove('hidden');
    $('tgPairHint').textContent = `Open your bot (@${res.bot_username || 'your_bot'}) on Telegram and send: /pair ${pin}`;

    clearInterval(appState.pairPollTimer);
    appState.pairPollTimer = setInterval(async () => {
      try {
        const cur = await apiJson('/api/notifier');
        if (cur.telegram_chat_id) {
          clearInterval(appState.pairPollTimer);
          appState.pairPollTimer = null;
          $('tgChatIdInput').value = cur.telegram_chat_id;
          $('tgPairPinBadge').classList.add('hidden');
          $('tgPairHint').textContent = `Paired! Authorized Chat ID: ${cur.telegram_chat_id}`;
          updateTelegramHeader(true);
          showToast('Telegram paired successfully!');
        }
      } catch (_) {}
    }, 2000);
  } catch (err) {
    showToast(err.message, 4200);
  }
}

async function testNotifier() {
  try {
    await saveNotifierSettings();
    const res = await apiJson('/api/test-notify', { method: 'POST', body: '{}' });
    showToast(res.message || 'Test message sent.');
  } catch (err) {
    showToast(err.message, 4000);
  }
}

/* ==================== Scheduler ==================== */
function onSchedModeChange() {
  const isDelay = $('schedMode').value === 'delay';
  $('schedDelayWrap').classList.toggle('hidden', !isDelay);
  $('schedTimeWrap').classList.toggle('hidden', isDelay);
}

async function applySchedule() {
  if (!appState.jobs.some((j) => j.enabled)) {
    showToast('Add and enable at least one job to schedule.');
    return;
  }
  try {
    const mode = $('schedMode').value;
    const res = await apiJson('/api/schedule', {
      method: 'POST',
      body: JSON.stringify({
        mode,
        minutes: Number($('schedMinutes').value || 30),
        target_time: $('schedTime').value || '23:30',
        jobs: appState.jobs.map(serializeJobForApi),
        post_action: $('postActionSelect').value || 'none',
      }),
    });
    closeModal('modalSchedule');
    showToast(`Render scheduled for ${res.schedule.fire_at_label}`);
    await pollStatusOnce();
  } catch (err) {
    showToast(err.message, 3800);
  }
}

async function cancelSchedule() {
  try {
    await apiJson('/api/schedule', { method: 'DELETE' });
    closeModal('modalSchedule');
    showToast('Schedule cleared.');
    await pollStatusOnce();
  } catch (err) { showToast(err.message); }
}

/* ==================== Settings, Backups, Exports, Release Notes, Updater ==================== */
function selectSettingsTab(tab) {
  ['general', 'python', 'export'].forEach((t) => {
    $('stab' + t[0].toUpperCase() + t.slice(1)).classList.toggle('active', t === tab);
    $('spane' + t[0].toUpperCase() + t.slice(1)).classList.toggle('hidden', t !== tab);
  });
}

async function saveGlobalPythonScript() {
  const val = $('globalPyScript').value.trim();
  appState.globalPythonScript = val;
  try {
    await apiJson('/api/settings', { method: 'POST', body: JSON.stringify({ global_python_script: val }) });
    showToast('Global Python script saved.');
  } catch (err) {
    showToast(`Failed to save script: ${err.message}`, 4000);
  }
}

function triggerImportBackup() { $('hiddenBackupFileInput').click(); }

function onBackupFileChosen(ev) {
  const f = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!f) return;
  const r = new FileReader();
  r.onload = async () => {
    try {
      const bundle = JSON.parse(String(r.result));
      const res = await apiJson('/api/settings/import', { method: 'POST', body: JSON.stringify(bundle) });
      showToast('Backup settings & queue restored! Telegram bot reconnected.');
      await bootstrapApp();
      if (res.queue && Array.isArray(res.queue.jobs)) {
        appState.jobs = res.queue.jobs.map((it) => makeEmptyJob(it));
        renderQueue();
      }
    } catch (err) { showToast(err.message, 4200); }
  };
  r.readAsText(f);
}

async function resetWindowSize() {
  try {
    await apiJson('/api/window/reset', { method: 'POST', body: '{}' });
    _syncMaxIcon(false);
    showToast('Window size reset to 1120x660.');
  } catch (err) { showToast(err.message); }
}

async function runDoctorReport() {
  try {
    const doc = await apiJson('/api/doctor');
    const summary = `OS: ${doc.os} | GPU: ${doc.gpu.gpu_name} | Blenders: ${doc.blenders.length} | FFmpeg: ${doc.ffmpeg ? 'OK' : 'Missing'}`;
    setTicker(summary, doc.notes?.length ? 'warn' : 'ok');
    showToast(summary, 4500);
  } catch (err) { showToast(err.message); }
}

async function exportBatchScript(shell) {
  try {
    const res = await apiJson('/api/export-script', {
      method: 'POST',
      body: JSON.stringify({ shell, post_action: $('postActionSelect').value, jobs: appState.jobs.map(serializeJobForApi) }),
    });
    const blob = new Blob([res.content], { type: 'text/plain' });
    _triggerBlobDownload(blob, res.filename);
  } catch (err) { showToast(err.message, 3800); }
}

async function downloadPrefilledNotebook() {
  const first = appState.jobs.find((j) => j.enabled) || appState.jobs[0];
  if (!first) { showToast('Add at least one job first.'); return; }
  try {
    const qLines = appState.jobs.filter((j) => j.enabled).map((j) => `${j.label} :: ${j.input} => ${j.output}`).join('\n');
    const payload = appState.jobs.length > 1
      ? { queue_mode: true, queue_text: qLines, preset: first.preset, camera_mode: first.camera_mode }
      : serializeJobForApi(first);
    const res = await apiJson('/api/colab-notebook', { method: 'POST', body: JSON.stringify(payload) });
    const blob = new Blob([res.content], { type: 'application/json' });
    _triggerBlobDownload(blob, res.filename);
  } catch (err) { showToast(err.message, 4000); }
}

async function loadReleaseNotes() {
  try {
    const res = await apiJson('/api/release-notes');
    const releases = res.releases || [];
    $('releaseNotesBody').innerHTML = releases.map((rel) => `
      <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:8px">
        <div class="control-row" style="justify-content:space-between">
          <strong style="font-size:15px">Version ${escHtml(rel.version)}</strong>
          ${rel.latest ? '<span class="pill-badge accent">Latest</span>' : ''}
        </div>
        ${(rel.sections || []).map((sec) => `
          <div class="rn-band ${escHtml(sec.tone || '')}">${escHtml(sec.title)}</div>
          ${(sec.items || []).map((txt, i) => `
            <div class="rn-item"><span class="rn-num">${i + 1}</span><span>${escHtml(txt)}</span></div>`).join('')}
        `).join('')}
      </div>
    `).join('');
  } catch (err) {
    $('releaseNotesBody').textContent = `Could not load release notes: ${err.message}`;
  }
}

async function openHistoryModal() {
  openModal('modalHistory');
  try {
    const res = await apiJson('/api/history');
    const items = res.history || [];
    $('historyBody').innerHTML = items.length
      ? items.map((h) => `
          <div class="rn-item" style="justify-content:space-between;align-items:center">
            <div>
              <strong>${escHtml(h.label)}</strong>
              <span class="mono jd-helper" style="margin-left:8px">${escHtml(h.timestamp)}</span>
              <div class="mono jd-helper">${escHtml(h.backend)} &middot; ${h.frames_ok}/${h.frames_expected} frames &middot; ${h.elapsed_sec}s</div>
            </div>
            <span class="pill-badge ${h.status === 'DONE' ? 'ok' : 'warn'}">${escHtml(h.status)}</span>
          </div>`).join('')
      : '<div class="jd-helper">No completed render jobs recorded yet.</div>';
  } catch (err) { $('historyBody').textContent = err.message; }
}

async function checkAppUpdates(silent = false) {
  try {
    const info = await apiJson('/api/update/check');
    if (info.update_available) {
      $('updateBannerText').textContent = `rak-render v${info.latest_version} is available (currently v${info.current_version}).`;
      showEl('updateBanner');
    } else if (!silent) {
      showToast(info.error || `You are running the latest version (v${info.current_version}).`);
    }
  } catch (err) {
    if (!silent) showToast(err.message);
  }
}

async function applyAppUpdate() {
  try {
    await apiJson('/api/update/apply', { method: 'POST', body: '{}' });
    $('updateBannerText').textContent = 'Downloading update installer...';
    const iv = setInterval(async () => {
      try {
        const st = await apiJson('/api/update/status');
        $('updateBannerText').textContent = st.message || st.state;
        if (st.state === 'ERROR' || st.state === 'IDLE') clearInterval(iv);
      } catch (_) {}
    }, 1000);
  } catch (err) {
    showToast(err.message, 4500);
  }
}

async function saveQuickFooterPref() {
  try {
    await apiJson('/api/settings', {
      method: 'POST',
      body: JSON.stringify({
        notification_window: $('chkNotifications').checked,
        sound_alerts: $('chkSoundAlerts').checked,
        post_action: $('postActionSelect').value || 'none',
      }),
    });
  } catch (_) {}
}

/* ==================== Polling Loops ==================== */
async function pollStatusOnce() {
  try {
    const st = await apiJson('/api/status');
    const wasLost = appState.statusFailCount >= 3;
    appState.statusFailCount = 0;
    const prevRunning = appState.wasRunning;
    appState.status = st;
    appState.wasRunning = Boolean(st.running);

    if (prevRunning && !st.running) {
      playDoneChime(st.state === 'DONE');
      if ($('chkNotifications').checked && 'Notification' in window && Notification.permission === 'granted') {
        new Notification(`rak-render — ${st.state}`, { body: st.current_job || 'Queue finished' });
      }
    }

    const sp = $('statePill');
    const showState = Boolean(st.running || st.paused || st.state === 'DONE' || st.state === 'ERROR');
    sp.textContent = st.paused ? 'PAUSED' : st.state;
    sp.className = 'pill-badge mono ' + (st.state === 'DONE' ? 'ok' : (st.state === 'ERROR' ? 'warn' : (st.running ? 'accent' : ''))) + (showState ? '' : ' hidden');

    updatePrimaryActionButton();

    const pPill = $('tickerProgressPill');
    if (st.total_frames > 0 && (st.running || st.done_frames > 0)) {
      pPill.textContent = `${st.done_frames}/${st.total_frames}${st.eta_min ? ` · ETA ${st.eta_min.toFixed(1)}m` : ''}`;
      pPill.classList.remove('hidden');
    } else {
      pPill.classList.add('hidden');
    }

    if (st.logs && st.logs.length) {
      const last = st.logs[st.logs.length - 1];
      setTicker(last, st.state === 'ERROR' ? 'err' : (st.paused ? 'warn' : 'ok'));
    } else if (wasLost) {
      setTicker('Connection restored. Ready.', 'ok');
    }

    const sched = st.schedule || {};
    const sb = $('scheduleBadgeText');
    const sBtn = $('btnScheduleFooter');
    if (sched.active) {
      const mins = Math.max(1, Math.ceil((sched.remaining_sec || 0) / 60));
      sb.textContent = `${sched.fire_at_label} (${mins}m)`;
      sBtn.classList.add('armed');
    } else {
      sb.textContent = 'Immediate';
      sBtn.classList.remove('armed');
    }

    if (st.preview_ts && st.preview_ts !== appState.lastPreviewTs) {
      appState.lastPreviewTs = st.preview_ts;
      refreshShotThumbnails();
    }

    if (!$('modalConsole').classList.contains('hidden')) {
      renderLogsModal();
    }
  } catch (_) {
    appState.statusFailCount = (appState.statusFailCount || 0) + 1;
    if (appState.statusFailCount === 3) {
      setTicker('Connection to rak-render backend lost. Restart app if buttons do not respond.', 'err');
    }
  }
}

async function pollHardwareOnce() {
  try {
    const hw = await apiJson('/api/hardware');
    $('hwCpu').textContent = hw.cpu_util_pct != null ? `CPU ${hw.cpu_util_pct.toFixed(0)}%` : 'CPU --%';
    $('hwRam').textContent = (hw.ram_used_gb != null && hw.ram_total_gb != null)
      ? `RAM ${hw.ram_used_gb.toFixed(0)}/${hw.ram_total_gb.toFixed(0)}G`
      : 'RAM --';
    const shortGpu = String(hw.gpu_name || '')
      .replace(/^NVIDIA\s+GeForce\s+/i, '')
      .replace(/^NVIDIA\s+/i, '');
    $('hwGpu').textContent = hw.has_gpu
      ? `${shortGpu}${hw.gpu_util_pct != null ? ` ${hw.gpu_util_pct.toFixed(0)}%` : ''}`
      : 'CPU Only';
    $('hwGpu').title = hw.gpu_name || '';
  } catch (_) {}
}

async function consumeExternalQueueJobs() {
  try {
    const res = await apiJson('/api/queue/consume-external', { method: 'POST', body: '{}' });
    if (res.items && res.items.length) {
      for (const it of res.items) {
        const job = makeEmptyJob(it);
        appState.jobs.push(job);
        if (job.input && !/^https?:\/\//i.test(job.input)) inspectJob(job, false);
      }
      renderQueue();
      scheduleQueueSave();
      showToast(`Received ${res.items.length} job(s) from Blender add-on.`);
    }
  } catch (_) {}
}

async function bootstrapApp() {
  if (!initDesktopChrome()) scheduleDesktopChromeRetry(10);
  const skipSplash = location.search.includes('nosplash=1');
  if (skipSplash) dismissSplash(true);
  else setTimeout(() => dismissSplash(), 1500);
  const splashT0 = performance.now();
  setSplashProgress(28, 'Connecting to workspace...');

  try {
    const [cfg, qState, lanSt, notCfg] = await Promise.all([
      apiJson('/api/settings'),
      apiJson('/api/queue/state'),
      apiJson('/api/lan/status'),
      apiJson('/api/notifier'),
    ]);
    if (lanSt && lanSt.is_lan_client) dismissSplash(true);
    setSplashProgress(64, 'Restoring queue & settings...');

    applyTheme(cfg.theme || 'light');
    $('chkNotifications').checked = cfg.notification_window !== false;
    $('chkSoundAlerts').checked = cfg.sound_alerts !== false;
    $('postActionSelect').value = cfg.post_action || 'none';
    $('globalPyScript').value = cfg.global_python_script || '';
    appState.globalPythonScript = cfg.global_python_script || '';
    await setExecutionMode(cfg.execution_mode || 'local', false);

    if (qState.queue_name) $('queueNameInput').value = qState.queue_name;
    if (Array.isArray(qState.jobs) && qState.jobs.length && !appState.jobs.length) {
      appState.jobs = qState.jobs.map((it) => makeEmptyJob(it));
    }

    updateLanHeader(lanSt);
    updateTelegramHeader(Boolean(notCfg.telegram_token && notCfg.telegram_chat_id));
  } catch (_) {}

  setSplashProgress(88, 'Detecting Blender & GPUs...');
  await Promise.all([refreshBlenders(), pollBridgeOnce(), pollStatusOnce(), pollHardwareOnce(), refreshShotThumbnails()]);
  renderQueue();

  const elapsed = performance.now() - splashT0;
  const remain = skipSplash ? 0 : Math.max(0, Math.min(480, 480 - elapsed));
  setSplashProgress(100, 'Finalizing interface...');
  setTimeout(() => dismissSplash(skipSplash), remain);

  setTimeout(() => checkAppUpdates(true), 2500);
}

document.addEventListener('click', () => {
  if (appState.openPaletteId) { appState.openPaletteId = null; renderQueue(); }
});

bootstrapApp();
setInterval(pollStatusOnce, 1800);
setInterval(pollHardwareOnce, 3500);
setInterval(pollBridgeOnce, 5000);
setInterval(consumeExternalQueueJobs, 2500);

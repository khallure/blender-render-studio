from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from typing import Any, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL, __version__
from .config import (
    GuardConfig,
    JobSpec,
    PRESETS,
    VALID_CAMERA_MODES,
    VALID_ERROR_POLICIES,
    VALID_POST_ACTIONS,
    encode_quick_config,
    infer_label_from_input,
    job_from_dict,
    job_to_dict,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, GuardAbort, run_job, run_queue
from .environment import execute_post_render_action, run_doctor
from .notifier import NotifierConfig, RemoteNotifier
from .session import SessionStore
from .storage import authorize_local_drive


def build_colab_instructions(
    input_raw: str = "",
    output_raw: str = "",
    label: str = "",
    queue_text: str = "",
    preset: str = "opsi_a_studio",
    camera_mode: str = "auto",
    frame_range: str = "",
    max_crash_retries: int = 2,
    on_job_error: str = "skip",
    resolution_scale: Optional[int] = None,
    custom_samples: Optional[int] = None,
    scene_name: str = "",
    safety_guard: bool = True,
) -> Dict[str, Any]:
    warnings: List[str] = []
    if queue_text.strip():
        jobs = parse_queue_text(
            queue_text,
            preset=preset,
            camera_mode=camera_mode,
            frame_range=frame_range,
            guard=GuardConfig(enabled=bool(safety_guard), max_crash_retries=max_crash_retries, on_job_error=on_job_error),
            resolution_scale=resolution_scale,
            custom_samples=custom_samples,
            scene_name=scene_name,
        )
        colab_lines: List[str] = []
        for j in jobs:
            in_val = j.input_spec.raw.strip()
            out_val = j.output_spec.raw.strip()
            if j.input_spec.kind == "local":
                warnings.append(
                    f"[{j.tag}] Input berupa path lokal ({in_val}). Di Google Colab nanti, isi 'UPLOAD_LOKAL' atau pakai link file Google Drive."
                )
                in_val = "UPLOAD_LOKAL"
            if j.output_spec.kind == "local":
                warnings.append(
                    f"[{j.tag}] Output berupa folder lokal ({out_val}). Di Google Colab nanti, isi 'DOWNLOAD_LOKAL' atau pakai link folder Google Drive."
                )
                out_val = "DOWNLOAD_LOKAL"
            colab_lines.append(f"{j.label} :: {in_val} => {out_val}")
        info: Dict[str, Any] = {
            "colab_url": COLAB_NOTEBOOK_URL,
            "mode": "queue",
            "INPUT_BLEND": "",
            "OUTPUT_FOLDER": "",
            "JOB_LABEL": "",
            "MULTI_JOB_QUEUE": "\n".join(colab_lines),
            "QUALITY_PRESET": preset,
            "CAMERA_MODE": camera_mode,
            "FRAME_RANGE": frame_range,
            "SAFETY_GUARD": bool(safety_guard),
            "MAX_CRASH_RETRIES": max_crash_retries,
            "ON_JOB_ERROR": on_job_error,
            "RESOLUTION_SCALE": resolution_scale or 100,
            "CUSTOM_SAMPLES": custom_samples or 0,
            "SCENE_NAME": scene_name,
            "warnings": warnings,
        }
        info["QUICK_CONFIG"] = encode_quick_config(
            {
                "multi_job_queue": info["MULTI_JOB_QUEUE"],
                "quality_preset": info["QUALITY_PRESET"],
                "camera_mode": info["CAMERA_MODE"],
                "frame_range": info["FRAME_RANGE"],
                "safety_guard": info["SAFETY_GUARD"],
                "max_crash_retries": info["MAX_CRASH_RETRIES"],
                "on_job_error": info["ON_JOB_ERROR"],
                "resolution_scale": info["RESOLUTION_SCALE"],
                "custom_samples": info["CUSTOM_SAMPLES"],
                "scene_name": info["SCENE_NAME"],
            }
        )
        return info

    in_spec = parse_target(input_raw, role="input") if input_raw.strip() else None
    out_spec = parse_target(output_raw, role="output") if output_raw.strip() else None
    in_field = input_raw.strip()
    out_field = output_raw.strip()
    if in_spec and in_spec.kind == "local":
        warnings.append(
            f"Input adalah file lokal PC ({in_spec.value}). Di Colab isi 'UPLOAD_LOKAL' lalu pilih filenya saat diminta, atau upload dulu ke Google Drive."
        )
        in_field = "UPLOAD_LOKAL"
    if out_spec and out_spec.kind == "local":
        warnings.append(
            f"Output adalah folder lokal PC ({out_spec.value}). Di Colab isi 'DOWNLOAD_LOKAL' (hasil auto-download ZIP), atau pakai folder Google Drive."
        )
        out_field = "DOWNLOAD_LOKAL"

    auto_lbl = sanitize_label(label) if label.strip() else (infer_label_from_input(in_spec) if in_spec else "RenderJob")
    info = {
        "colab_url": COLAB_NOTEBOOK_URL,
        "mode": "single",
        "INPUT_BLEND": in_field,
        "OUTPUT_FOLDER": out_field,
        "JOB_LABEL": auto_lbl,
        "MULTI_JOB_QUEUE": "",
        "QUALITY_PRESET": preset,
        "CAMERA_MODE": camera_mode,
        "FRAME_RANGE": frame_range,
        "SAFETY_GUARD": bool(safety_guard),
        "MAX_CRASH_RETRIES": max_crash_retries,
        "ON_JOB_ERROR": on_job_error,
        "RESOLUTION_SCALE": resolution_scale or 100,
        "CUSTOM_SAMPLES": custom_samples or 0,
        "SCENE_NAME": scene_name,
        "warnings": warnings,
    }
    info["QUICK_CONFIG"] = encode_quick_config(
        {
            "input_blend": info["INPUT_BLEND"],
            "output_folder": info["OUTPUT_FOLDER"],
            "job_label": info["JOB_LABEL"],
            "quality_preset": info["QUALITY_PRESET"],
            "camera_mode": info["CAMERA_MODE"],
            "frame_range": info["FRAME_RANGE"],
            "safety_guard": info["SAFETY_GUARD"],
            "max_crash_retries": info["MAX_CRASH_RETRIES"],
            "on_job_error": info["ON_JOB_ERROR"],
            "resolution_scale": info["RESOLUTION_SCALE"],
            "custom_samples": info["CUSTOM_SAMPLES"],
            "scene_name": info["SCENE_NAME"],
        }
    )
    return info


def generate_batch_script(jobs: List[JobSpec], shell: str = "bat", post_action: str = "none") -> str:
    """Generate standalone .bat or .sh file to execute queued jobs sequentially."""
    is_win = shell.lower() == "bat"
    lines: List[str] = []
    if is_win:
        lines.extend(["@echo off", "setlocal", "echo rak-render Batch Queue", ""])
    else:
        lines.extend(["#!/usr/bin/env bash", "set -euo pipefail", 'echo "rak-render Batch Queue"', ""])

    for j in jobs:
        if not j.enabled:
            continue
        cmd_parts = [
            "python" if is_win else "python3",
            "-m",
            "render_studio.cli",
            "render",
            "--input",
            f'"{j.input_spec.raw or j.input_spec.value}"',
            "--output",
            f'"{j.output_spec.raw or j.output_spec.value}"',
            "--label",
            f'"{j.label}"',
            "--preset",
            j.preset,
            "--camera-mode",
            j.camera_mode,
            "--retries",
            str(j.guard.max_crash_retries),
        ]
        if j.frame_start is not None and j.frame_end is not None:
            fr = str(j.frame_start) if j.frame_start == j.frame_end else f"{j.frame_start}..{j.frame_end}"
            cmd_parts.extend(["--frames", fr])
        if j.frame_step and int(j.frame_step) > 1:
            cmd_parts.extend(["--step", str(int(j.frame_step))])
        if j.resolution_x:
            cmd_parts.extend(["--resolution-x", str(int(j.resolution_x))])
        if j.resolution_y:
            cmd_parts.extend(["--resolution-y", str(int(j.resolution_y))])
        if j.resolution_scale:
            cmd_parts.extend(["--resolution-scale", str(j.resolution_scale)])
        if j.custom_samples:
            cmd_parts.extend(["--samples", str(j.custom_samples)])
        if j.scene_name:
            cmd_parts.extend(["--scene", f'"{j.scene_name}"'])
        if j.render_engine:
            cmd_parts.extend(["--engine", j.render_engine])
        if j.view_layer:
            cmd_parts.extend(["--view-layer", f'"{j.view_layer}"'])
        if j.camera_name:
            cmd_parts.extend(["--camera-name", f'"{j.camera_name}"'])
        if j.python_script:
            cmd_parts.extend(["--pre-script", f'"{j.python_script}"'])
        if j.blender_bin:
            cmd_parts.extend(["--blender", f'"{j.blender_bin}"'])
        if not j.guard.enabled:
            cmd_parts.append("--no-guard")
        if j.allow_cpu:
            cmd_parts.append("--allow-cpu")
        lines.append(" ".join(cmd_parts))
        if not is_win and j.guard.on_job_error == "skip":
            lines[-1] += " || true"

    act = (post_action or "none").lower()
    if act != "none":
        lines.append("")
        if is_win:
            if act == "shutdown":
                lines.append("shutdown /s /t 60")
            elif act == "hibernate":
                lines.append("shutdown /h")
            elif act == "sleep":
                lines.append("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        else:
            if act == "shutdown":
                lines.append("systemctl poweroff")
            elif act == "hibernate":
                lines.append("systemctl hibernate")
            elif act == "sleep":
                lines.append("systemctl suspend")
    lines.append("")
    return "\r\n".join(lines) if is_win else "\n".join(lines)


def _make_cli_notifier(args: argparse.Namespace, store: SessionStore, cancel_ev: threading.Event, pause_ev: threading.Event, status_box: Dict[str, Any]) -> Optional[RemoteNotifier]:
    saved = store.load_notifier_config()
    cfg = NotifierConfig(
        telegram_token=(getattr(args, "telegram_token", "") or saved.get("telegram_token", "")).strip(),
        telegram_chat_id=(getattr(args, "telegram_chat_id", "") or saved.get("telegram_chat_id", "")).strip(),
        discord_webhook=(getattr(args, "discord_webhook", "") or saved.get("discord_webhook", "")).strip(),
    )
    if not cfg.is_enabled():
        return None
    n = RemoteNotifier(
        cfg,
        status_provider=lambda: (
            f"Job: {status_box.get('job', '-')} | State: {'PAUSED' if pause_ev.is_set() else 'RUNNING'}\n"
            f"Frames: {status_box.get('done', 0)}/{status_box.get('total', 0)} | ETA {status_box.get('eta', 0.0):.1f}m"
        ),
        preview_provider=lambda: status_box.get("preview"),
        on_pause=pause_ev.set,
        on_resume=pause_ev.clear,
        on_stop=cancel_ev.set,
    )
    n.start_bot_polling()
    return n


def _record_results(store: SessionStore, results: List[Dict[str, Any]]) -> None:
    for r in results:
        units = r.get("units") or {}
        f_ok = sum(u.get("frames_ok", 0) for u in units.values()) if units else 0
        f_exp = sum(u.get("frames_expected", 0) for u in units.values()) if units else 0
        status = "DONE" if r.get("all_complete") else r.get("status", "INCOMPLETE")
        store.append_history(
            {
                "tag": r.get("project", "P1"),
                "label": r.get("label", "-"),
                "backend": r.get("backend", "-"),
                "status": status,
                "frames_ok": f_ok,
                "frames_expected": f_exp,
                "elapsed_sec": r.get("elapsed_sec", 0),
                "output": r.get("output", ""),
            }
        )


def _cmd_doctor(args: argparse.Namespace) -> int:
    rep = run_doctor()
    if args.json:
        print(json.dumps(rep, indent=2))
        return 0
    print(f"rak-render v{__version__} — System Check")
    print(f"OS / Python     : {rep['os']} / Python {rep['python']}")
    gpu = rep["gpu"]
    print(f"NVIDIA GPU      : {gpu['gpu_name']} ({gpu['memory_total']}) | Driver {gpu['driver_version']} | Tier {gpu['tier']}")
    if rep["blenders"]:
        for b in rep["blenders"]:
            print(f"Local Blender   : v{b['version']} -> {b['path']}")
    else:
        print("Local Blender   : NOT FOUND (Google Colab GPU mode remains available)")
    print(f"FFmpeg          : {rep['ffmpeg'] or 'NOT FOUND (MP4 auto-pack disabled)'}")
    print(f"Local Drive API : {'READY' if rep['local_gdrive_token_ready'] else 'Optional (Drive Desktop / Colab work out of the box)'}")
    for note in rep["notes"]:
        print(f"Note            : {note}")
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    in_spec = parse_target(args.input, role="input")
    out_spec = parse_target(args.output, role="output")
    if args.backend == "colab":
        info = build_colab_instructions(
            input_raw=args.input,
            output_raw=args.output,
            label=args.label or "",
            preset=args.preset,
            camera_mode=args.camera_mode,
            frame_range=args.frames or "",
            max_crash_retries=args.retries,
            on_job_error=args.on_error,
            resolution_scale=args.resolution_scale,
            custom_samples=args.samples,
            scene_name=args.scene or "",
        )
        print("Buka Google Colab 1-Klik:", info["colab_url"])
        print("Isi Form Cell di Colab:")
        print(f"  INPUT_BLEND   = {info['INPUT_BLEND']}")
        print(f"  OUTPUT_FOLDER = {info['OUTPUT_FOLDER']}")
        print(f"  JOB_LABEL     = {info['JOB_LABEL']}")
        print(f"  QUALITY_PRESET= {info['QUALITY_PRESET']}")
        for w in info["warnings"]:
            print("Catatan:", w)
        return 0

    f_start, f_end = parse_frame_range(args.frames or "")
    lbl = sanitize_label(args.label) if args.label else infer_label_from_input(in_spec)
    job = JobSpec(
        tag="P1",
        label=lbl,
        input_spec=in_spec,
        output_spec=out_spec,
        preset=args.preset,
        camera_mode=args.camera_mode,
        frame_start=f_start,
        frame_end=f_end,
        guard=GuardConfig(
            enabled=not args.no_guard,
            max_crash_retries=max(0, args.retries),
            on_job_error=args.on_error,
        ),
        allow_cpu=args.allow_cpu,
        resolution_scale=args.resolution_scale,
        custom_samples=args.samples,
        scene_name=args.scene or "",
        frame_step=getattr(args, "step", None),
        resolution_x=getattr(args, "resolution_x", None),
        resolution_y=getattr(args, "resolution_y", None),
        render_engine=getattr(args, "engine", "") or "",
        view_layer=getattr(args, "view_layer", "") or "",
        camera_name=getattr(args, "camera_name", "") or "",
        python_script=getattr(args, "pre_script", "") or "",
    )
    store = SessionStore()
    cancel_ev, pause_ev = threading.Event(), threading.Event()
    status_box: Dict[str, Any] = {"job": lbl, "done": 0, "total": 0, "eta": 0.0, "preview": os.path.join(store.state_dir, "latest_preview.png")}

    def _ev(ev: Dict[str, Any]) -> None:
        if ev.get("type") == "unit_start":
            status_box["done"], status_box["total"] = ev.get("existing", 0), ev.get("total", 0)
        elif ev.get("type") == "progress":
            status_box["done"], status_box["total"], status_box["eta"] = ev.get("done", 0), ev.get("total", 0), ev.get("eta_min", 0.0)

    notifier = _make_cli_notifier(args, store, cancel_ev, pause_ev, status_box)
    store.save_session([job], status="RUNNING", current_index=0)
    try:
        res = run_job(
            job,
            backend=args.backend,
            blender_bin=args.blender,
            cancel_event=cancel_ev,
            pause_event=pause_ev,
            event_cb=_ev,
            notifier=notifier,
            preview_out_path=status_box["preview"],
        )
        _record_results(store, [res])
        store.clear_session()
        if args.post_action != "none":
            execute_post_render_action(args.post_action)
        return 0 if res.get("all_complete", False) else 2
    except GuardAbort as ga:
        _record_results(store, [{"project": job.tag, "label": job.label, "status": "GUARD_STOPPED", "report": ga.report}])
        store.save_session([job], status="STOPPED", current_index=0)
        return 3
    except CancelledByUser:
        store.save_session([job], status="STOPPED", current_index=0)
        return 130
    finally:
        if notifier:
            notifier.stop_bot_polling()


def _load_jobs_from_file(path: str, args: argparse.Namespace) -> List[JobSpec]:
    guard = GuardConfig(
        enabled=not args.no_guard,
        max_crash_retries=max(0, args.retries),
        on_job_error=args.on_error,
    )
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()
    if path.lower().endswith(".json"):
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError("File JSON antrean harus berupa list of objects.")
        jobs: List[JobSpec] = []
        for idx, item in enumerate(data, start=1):
            merged = dict(item)
            merged.setdefault("preset", args.preset)
            merged.setdefault("camera_mode", args.camera_mode)
            merged.setdefault("frames", args.frames or "")
            merged.setdefault("allow_cpu", args.allow_cpu)
            if args.resolution_scale is not None and not merged.get("resolution_scale"):
                merged["resolution_scale"] = args.resolution_scale
            if args.samples is not None and not merged.get("custom_samples"):
                merged["custom_samples"] = args.samples
            if getattr(args, "scene", "") and not merged.get("scene_name"):
                merged["scene_name"] = args.scene
            merged.setdefault("guard_enabled", not args.no_guard)
            merged.setdefault("max_crash_retries", max(0, args.retries))
            merged.setdefault("on_job_error", args.on_error)
            jobs.append(job_from_dict(merged, index=idx))
        return jobs
    return parse_queue_text(
        raw,
        preset=args.preset,
        camera_mode=args.camera_mode,
        frame_range=args.frames or "",
        guard=guard,
        allow_cpu=args.allow_cpu,
        resolution_scale=args.resolution_scale,
        custom_samples=args.samples,
        scene_name=getattr(args, "scene", "") or "",
    )


def _cmd_queue(args: argparse.Namespace) -> int:
    jobs = _load_jobs_from_file(args.file, args)
    if not jobs:
        print("Antrean kosong.")
        return 1
    store = SessionStore()
    cancel_ev, pause_ev = threading.Event(), threading.Event()
    status_box: Dict[str, Any] = {"job": "", "done": 0, "total": 0, "eta": 0.0, "preview": os.path.join(store.state_dir, "latest_preview.png")}

    def _ev(ev: Dict[str, Any]) -> None:
        if ev.get("type") == "start":
            status_box["job"] = f"{ev.get('job_tag', '')} {ev.get('job_label', '')}".strip()
        elif ev.get("type") == "unit_start":
            status_box["done"], status_box["total"] = ev.get("existing", 0), ev.get("total", 0)
        elif ev.get("type") == "progress":
            status_box["done"], status_box["total"], status_box["eta"] = ev.get("done", 0), ev.get("total", 0), ev.get("eta_min", 0.0)

    notifier = _make_cli_notifier(args, store, cancel_ev, pause_ev, status_box)
    store.save_session(jobs, status="RUNNING", current_index=0)
    try:
        results = run_queue(
            jobs,
            backend=args.backend,
            blender_bin=args.blender,
            cancel_event=cancel_ev,
            pause_event=pause_ev,
            event_cb=_ev,
            notifier=notifier,
            preview_out_path=status_box["preview"],
            on_job_error=args.on_error,
        )
        _record_results(store, results)
        store.clear_session()
        if args.post_action != "none":
            execute_post_render_action(args.post_action)
        enabled_jobs = [j for j in jobs if j.enabled]
        ok = all(r.get("all_complete", False) for r in results) and len(results) == len(enabled_jobs)
        return 0 if ok else 2
    except CancelledByUser:
        store.save_session(jobs, status="STOPPED", current_index=0)
        return 130
    finally:
        if notifier:
            notifier.stop_bot_polling()


def _cmd_export_script(args: argparse.Namespace) -> int:
    jobs = _load_jobs_from_file(args.queue_file, args)
    shell = "sh" if args.out.lower().endswith(".sh") else "bat"
    script = generate_batch_script(jobs, shell=shell, post_action=args.post_action)
    with open(args.out, "w", encoding="utf-8", newline="") as fh:
        fh.write(script)
    print(f"Script antrean diekspor ke: {os.path.abspath(args.out)} ({len(jobs)} jobs)")
    return 0


def _cmd_colab_link(args: argparse.Namespace) -> int:
    q_txt = ""
    if args.queue_file:
        with open(args.queue_file, "r", encoding="utf-8") as fh:
            q_txt = fh.read()
    info = build_colab_instructions(
        input_raw=args.input or "",
        output_raw=args.output or "",
        label=args.label or "",
        queue_text=q_txt,
        preset=args.preset,
        camera_mode=args.camera_mode,
        frame_range=args.frames or "",
        max_crash_retries=args.retries,
        on_job_error=args.on_error,
        resolution_scale=args.resolution_scale,
        custom_samples=args.samples,
        scene_name=args.scene or "",
    )
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    from .web_ui import serve_ui

    serve_ui(port=args.port, open_browser=not args.no_browser, lan_mode=args.lan)
    return 0


def _cmd_auth_drive(args: argparse.Namespace) -> int:
    token_path = authorize_local_drive(client_secret_path=args.client_secret)
    print(f"SUCCESS! Local Google Drive token saved to: {token_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="rak-render", description="rak-render — Portable hybrid Blender batch render studio (Local PC + Google Colab GPU).")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check GPU, installed Blender versions, FFmpeg, and Google Drive readiness.")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    def _add_render_opts(p: argparse.ArgumentParser) -> None:
        p.add_argument("--backend", choices=["auto", "local", "colab"], default="auto")
        p.add_argument("--preset", choices=list(PRESETS.keys()), default="opsi_a_studio")
        p.add_argument("--camera-mode", choices=list(VALID_CAMERA_MODES), default="auto")
        p.add_argument("--frames", default="", help="Example: 1..120 or 0-575")
        p.add_argument("--step", type=int, default=None, help="Frame step (>= 1)")
        p.add_argument("--resolution-x", type=int, default=None, help="Override width px")
        p.add_argument("--resolution-y", type=int, default=None, help="Override height px")
        p.add_argument("--resolution-scale", type=int, default=None, help="Override resolution scale (10..200)")
        p.add_argument("--samples", type=int, default=None, help="Override sample count")
        p.add_argument("--scene", default="", help="Select Scene name inside .blend")
        p.add_argument("--engine", default="", help="Override engine (CYCLES, BLENDER_EEVEE_NEXT, BLENDER_WORKBENCH)")
        p.add_argument("--view-layer", default="", help="Render only specific View Layer")
        p.add_argument("--camera-name", default="", help="Render only specific Camera name")
        p.add_argument("--pre-script", default="", help="Run Python script before rendering")
        p.add_argument("--retries", type=int, default=2, help="Auto-retry count on crash/timeout")
        p.add_argument("--on-error", choices=list(VALID_ERROR_POLICIES), default="skip")
        p.add_argument("--post-action", choices=list(VALID_POST_ACTIONS), default="none")
        p.add_argument("--telegram-token", default="")
        p.add_argument("--telegram-chat-id", default="")
        p.add_argument("--discord-webhook", default="")
        p.add_argument("--no-guard", action="store_true", help="Disable Safety Guard")
        p.add_argument("--allow-cpu", action="store_true", help="Allow CPU fallback if GPU unavailable")
        p.add_argument("--blender", default=None, help="Explicit path to Blender executable")

    p_ren = sub.add_parser("render", help="Render a .blend file to a local folder or Google Drive.")
    p_ren.add_argument("--input", required=True, help="Local .blend path or Google Drive file link/ID")
    p_ren.add_argument("--output", required=True, help="Local destination folder or Google Drive folder link/ID")
    p_ren.add_argument("--label", default="", help="Job label name")
    _add_render_opts(p_ren)
    p_ren.set_defaults(func=_cmd_render)

    p_q = sub.add_parser("queue", help="Run a batch queue from a .txt or .json file.")
    p_q.add_argument("--file", required=True)
    _add_render_opts(p_q)
    p_q.set_defaults(func=_cmd_queue)

    p_exp = sub.add_parser("export-script", help="Export queue to a standalone .bat or .sh script.")
    p_exp.add_argument("--queue-file", required=True)
    p_exp.add_argument("--out", required=True)
    _add_render_opts(p_exp)
    p_exp.set_defaults(func=_cmd_export_script)

    p_cl = sub.add_parser("colab-link", help="Generate 1-click Google Colab URL and prefilled form config.")
    p_cl.add_argument("--input", default="")
    p_cl.add_argument("--output", default="")
    p_cl.add_argument("--label", default="")
    p_cl.add_argument("--queue-file", default="")
    p_cl.add_argument("--preset", choices=list(PRESETS.keys()), default="opsi_a_studio")
    p_cl.add_argument("--camera-mode", choices=list(VALID_CAMERA_MODES), default="auto")
    p_cl.add_argument("--frames", default="")
    p_cl.add_argument("--resolution-scale", type=int, default=None)
    p_cl.add_argument("--samples", type=int, default=None)
    p_cl.add_argument("--scene", default="")
    p_cl.add_argument("--retries", type=int, default=2)
    p_cl.add_argument("--on-error", choices=list(VALID_ERROR_POLICIES), default="skip")
    p_cl.set_defaults(func=_cmd_colab_link)

    p_ui = sub.add_parser("ui", help="Launch the local rak-render Web Studio UI.")
    p_ui.add_argument("--port", type=int, default=8765)
    p_ui.add_argument("--no-browser", action="store_true")
    p_ui.add_argument("--lan", action="store_true", help="Allow phone/tablet access on the same Wi-Fi with PIN")
    p_ui.set_defaults(func=_cmd_ui)

    p_ad = sub.add_parser("auth-drive", help="Sign in to Google Drive once locally (optional when not using Drive Desktop).")
    p_ad.add_argument("--client-secret", default=None)
    p_ad.set_defaults(func=_cmd_auth_drive)

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

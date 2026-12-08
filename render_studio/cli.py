from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import COLAB_NOTEBOOK_URL, __version__
from .config import (
    GuardConfig,
    JobSpec,
    PRESETS,
    VALID_CAMERA_MODES,
    infer_label_from_input,
    parse_frame_range,
    parse_queue_text,
    parse_target,
    sanitize_label,
)
from .engine import CancelledByUser, GuardAbort, run_job, run_queue
from .environment import run_doctor
from .storage import authorize_local_drive


def build_colab_instructions(
    input_raw: str = "",
    output_raw: str = "",
    label: str = "",
    queue_text: str = "",
    preset: str = "opsi_a_studio",
    camera_mode: str = "auto",
    frame_range: str = "",
) -> Dict[str, Any]:
    warnings: List[str] = []
    if queue_text.strip():
        jobs = parse_queue_text(queue_text, preset=preset, camera_mode=camera_mode, frame_range=frame_range)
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
        return {
            "colab_url": COLAB_NOTEBOOK_URL,
            "mode": "queue",
            "INPUT_BLEND": "",
            "OUTPUT_FOLDER": "",
            "JOB_LABEL": "",
            "MULTI_JOB_QUEUE": "\n".join(colab_lines),
            "QUALITY_PRESET": preset,
            "CAMERA_MODE": camera_mode,
            "FRAME_RANGE": frame_range,
            "warnings": warnings,
        }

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
    return {
        "colab_url": COLAB_NOTEBOOK_URL,
        "mode": "single",
        "INPUT_BLEND": in_field,
        "OUTPUT_FOLDER": out_field,
        "JOB_LABEL": auto_lbl,
        "MULTI_JOB_QUEUE": "",
        "QUALITY_PRESET": preset,
        "CAMERA_MODE": camera_mode,
        "FRAME_RANGE": frame_range,
        "warnings": warnings,
    }


def _cmd_doctor(args: argparse.Namespace) -> int:
    rep = run_doctor()
    if args.json:
        print(json.dumps(rep, indent=2))
        return 0
    print(f"Blender Render Studio v{__version__} — Cek Kesehatan Mesin")
    print(f"OS / Python     : {rep['os']} / Python {rep['python']}")
    gpu = rep["gpu"]
    print(f"GPU NVIDIA      : {gpu['gpu_name']} ({gpu['memory_total']}) | Driver {gpu['driver_version']} | Tier {gpu['tier']}")
    if rep["blenders"]:
        for b in rep["blenders"]:
            print(f"Blender Lokal   : v{b['version']} -> {b['path']}")
    else:
        print("Blender Lokal   : TIDAK DITEMUKAN (bisa tetap pakai mode Google Colab GPU)")
    print(f"FFmpeg          : {rep['ffmpeg'] or 'TIDAK ADA (MP4 auto-pack nonaktif)'}")
    print(f"Drive API Lokal : {'SIAP' if rep['local_gdrive_token_ready'] else 'Belum setup (opsional; Drive Desktop / Colab langsung jalan)'}")
    for note in rep["notes"]:
        print(f"Catatan         : {note}")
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
        guard=GuardConfig(enabled=not args.no_guard),
        allow_cpu=args.allow_cpu,
    )
    try:
        res = run_job(job, backend=args.backend, blender_bin=args.blender)
        return 0 if res.get("all_complete", False) else 2
    except GuardAbort:
        return 3
    except CancelledByUser:
        return 130


def _load_jobs_from_file(path: str, args: argparse.Namespace) -> List[JobSpec]:
    guard = GuardConfig(enabled=not args.no_guard)
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()
    if path.lower().endswith(".json"):
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError("File JSON antrean harus berupa list of objects.")
        jobs: List[JobSpec] = []
        for idx, item in enumerate(data, start=1):
            in_spec = parse_target(item["input"], role="input")
            out_spec = parse_target(item["output"], role="output")
            f_start, f_end = parse_frame_range(item.get("frames", args.frames or ""))
            lbl = sanitize_label(item.get("label", "")) if item.get("label") else infer_label_from_input(in_spec, idx)
            jobs.append(
                JobSpec(
                    tag=f"P{idx}",
                    label=lbl,
                    input_spec=in_spec,
                    output_spec=out_spec,
                    preset=item.get("preset", args.preset),
                    camera_mode=item.get("camera_mode", args.camera_mode),
                    frame_start=f_start,
                    frame_end=f_end,
                    guard=guard,
                    allow_cpu=bool(item.get("allow_cpu", args.allow_cpu)),
                )
            )
        return jobs
    return parse_queue_text(
        raw,
        preset=args.preset,
        camera_mode=args.camera_mode,
        frame_range=args.frames or "",
        guard=guard,
        allow_cpu=args.allow_cpu,
    )


def _cmd_queue(args: argparse.Namespace) -> int:
    jobs = _load_jobs_from_file(args.file, args)
    if not jobs:
        print("Antrean kosong.")
        return 1
    results = run_queue(jobs, backend=args.backend, blender_bin=args.blender)
    ok = all(r.get("all_complete", False) for r in results) and len(results) == len(jobs)
    return 0 if ok else 2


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
    )
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    from .web_ui import serve_ui

    serve_ui(port=args.port, open_browser=not args.no_browser)
    return 0


def _cmd_auth_drive(args: argparse.Namespace) -> int:
    token_path = authorize_local_drive(client_secret_path=args.client_secret)
    print(f"SUKSES! Token Google Drive lokal tersimpan di: {token_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="blender-render-studio", description="Portable hybrid Blender render system.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Cek GPU, Blender terpasang, FFmpeg, dan kesiapan Drive di PC ini.")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    def _add_render_opts(p: argparse.ArgumentParser) -> None:
        p.add_argument("--backend", choices=["auto", "local", "colab"], default="auto")
        p.add_argument("--preset", choices=list(PRESETS.keys()), default="opsi_a_studio")
        p.add_argument("--camera-mode", choices=list(VALID_CAMERA_MODES), default="auto")
        p.add_argument("--frames", default="", help="Contoh: 1..120 atau 0-575")
        p.add_argument("--no-guard", action="store_true", help="Matikan Safety Guard")
        p.add_argument("--allow-cpu", action="store_true", help="Izinkan render CPU jika GPU lokal tidak mendukung")
        p.add_argument("--blender", default=None, help="Path eksplisit ke blender executable")

    p_ren = sub.add_parser("render", help="Render 1 file .blend ke folder lokal atau Google Drive.")
    p_ren.add_argument("--input", required=True, help="Path .blend lokal atau link/ID Google Drive")
    p_ren.add_argument("--output", required=True, help="Folder tujuan lokal atau link/ID folder Google Drive")
    p_ren.add_argument("--label", default="", help="Nama label job")
    _add_render_opts(p_ren)
    p_ren.set_defaults(func=_cmd_render)

    p_q = sub.add_parser("queue", help="Jalankan antrean batch dari file .txt atau .json.")
    p_q.add_argument("--file", required=True)
    _add_render_opts(p_q)
    p_q.set_defaults(func=_cmd_queue)

    p_cl = sub.add_parser("colab-link", help="Hasilkan link Google Colab 1-klik + form siap tempel.")
    p_cl.add_argument("--input", default="")
    p_cl.add_argument("--output", default="")
    p_cl.add_argument("--label", default="")
    p_cl.add_argument("--queue-file", default="")
    p_cl.add_argument("--preset", choices=list(PRESETS.keys()), default="opsi_a_studio")
    p_cl.add_argument("--camera-mode", choices=list(VALID_CAMERA_MODES), default="auto")
    p_cl.add_argument("--frames", default="")
    p_cl.set_defaults(func=_cmd_colab_link)

    p_ui = sub.add_parser("ui", help="Buka Launcher Web Studio di PC lokal.")
    p_ui.add_argument("--port", type=int, default=8765)
    p_ui.add_argument("--no-browser", action="store_true")
    p_ui.set_defaults(func=_cmd_ui)

    p_ad = sub.add_parser("auth-drive", help="Login Google Drive lokal 1x (opsional untuk PC tanpa Drive Desktop).")
    p_ad.add_argument("--client-secret", default=None)
    p_ad.set_defaults(func=_cmd_auth_drive)

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

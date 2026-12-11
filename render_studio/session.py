from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Optional

from .config import JobSpec, job_from_dict, job_to_dict


class SessionStore:
    """Atomic local storage under ~/.blender-render-studio for recovery, queues, history, and notifier config."""

    def __init__(self, state_dir: Optional[str] = None) -> None:
        self.state_dir = os.path.abspath(os.path.expanduser(state_dir or "~/.blender-render-studio"))
        os.makedirs(self.state_dir, exist_ok=True)
        self.session_path = os.path.join(self.state_dir, "session_state.json")
        self.history_path = os.path.join(self.state_dir, "history.json")
        self.notifier_path = os.path.join(self.state_dir, "notifier.json")
        self.queue_path = os.path.join(self.state_dir, "current_queue.json")

    def _write_json(self, path: str, payload: Any) -> None:
        os.makedirs(self.state_dir, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)

    def _read_json(self, path: str, default: Any) -> Any:
        if not os.path.isfile(path):
            return default
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return default

    def save_current_queue(self, jobs: List[Dict[str, Any]], queue_name: str = "New Queue") -> Dict[str, Any]:
        doc = {
            "version": 4,
            "queue_name": str(queue_name or "New Queue").strip() or "New Queue",
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "jobs": list(jobs or []),
        }
        self._write_json(self.queue_path, doc)
        return doc

    def load_current_queue(self) -> Dict[str, Any]:
        doc = self._read_json(self.queue_path, {})
        if not isinstance(doc, dict):
            return {"version": 4, "queue_name": "New Queue", "jobs": []}
        return {
            "version": 4,
            "queue_name": str(doc.get("queue_name") or "New Queue"),
            "updated_at": str(doc.get("updated_at") or ""),
            "jobs": list(doc.get("jobs") or []) if isinstance(doc.get("jobs"), list) else [],
        }

    def save_session(
        self,
        jobs: List[JobSpec],
        status: str,
        current_index: int = 0,
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        doc = {
            "status": status,
            "current_index": int(current_index),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "jobs": [job_to_dict(j) for j in jobs],
            "meta": meta or {},
        }
        self._write_json(self.session_path, doc)
        return doc

    def load_session(self) -> Optional[Dict[str, Any]]:
        doc = self._read_json(self.session_path, None)
        if not isinstance(doc, dict):
            return None
        if doc.get("status") not in ("RUNNING", "PAUSED", "STOPPED", "ERROR"):
            return None
        if not doc.get("jobs"):
            return None
        return doc

    def load_session_jobs(self) -> List[JobSpec]:
        doc = self.load_session()
        if not doc:
            return []
        return [job_from_dict(item, index=idx) for idx, item in enumerate(doc.get("jobs", []), start=1)]

    def clear_session(self) -> None:
        if os.path.isfile(self.session_path):
            os.remove(self.session_path)

    def append_history(self, entry: Dict[str, Any], max_entries: int = 50) -> List[Dict[str, Any]]:
        history = self.load_history()
        rec = dict(entry)
        rec.setdefault("timestamp", time.strftime("%Y-%m-%d %H:%M:%S"))
        history.insert(0, rec)
        trimmed = history[: max(1, int(max_entries))]
        self._write_json(self.history_path, trimmed)
        return trimmed

    def load_history(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.history_path, [])
        return data if isinstance(data, list) else []

    def save_notifier_config(self, cfg: Dict[str, str]) -> Dict[str, str]:
        clean = {
            "telegram_token": str(cfg.get("telegram_token") or "").strip(),
            "telegram_chat_id": str(cfg.get("telegram_chat_id") or "").strip(),
            "discord_webhook": str(cfg.get("discord_webhook") or "").strip(),
        }
        self._write_json(self.notifier_path, clean)
        return clean

    def load_notifier_config(self) -> Dict[str, str]:
        saved = self._read_json(self.notifier_path, {})
        if not isinstance(saved, dict):
            saved = {}
        return {
            "telegram_token": str(saved.get("telegram_token") or os.environ.get("BRS_TELEGRAM_TOKEN") or "").strip(),
            "telegram_chat_id": str(saved.get("telegram_chat_id") or os.environ.get("BRS_TELEGRAM_CHAT_ID") or "").strip(),
            "discord_webhook": str(saved.get("discord_webhook") or os.environ.get("BRS_DISCORD_WEBHOOK") or "").strip(),
        }

    def export_settings_backup(self, desktop_settings: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "schema": "rak-render-backup-v1",
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "desktop_settings": dict(desktop_settings or {}),
            "notifier": self.load_notifier_config(),
            "queue": self.load_current_queue(),
        }

    def import_settings_backup(
        self,
        bundle: Dict[str, Any],
        save_desktop_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not isinstance(bundle, dict) or not str(bundle.get("schema") or "").startswith("rak-render-backup"):
            raise ValueError("Invalid backup JSON format (expected schema 'rak-render-backup-v1').")
        desktop_part = bundle.get("desktop_settings")
        notifier_part = bundle.get("notifier")
        queue_part = bundle.get("queue")
        saved_desktop: Dict[str, Any] = {}
        if isinstance(desktop_part, dict) and save_desktop_fn is not None:
            saved_desktop = save_desktop_fn(desktop_part)
        if isinstance(notifier_part, dict):
            self.save_notifier_config(notifier_part)
        if isinstance(queue_part, dict) and isinstance(queue_part.get("jobs"), list):
            self.save_current_queue(queue_part["jobs"], str(queue_part.get("queue_name") or "Restored Queue"))
        return {
            "ok": True,
            "desktop_settings": saved_desktop,
            "notifier": self.load_notifier_config(),
            "queue": self.load_current_queue(),
        }

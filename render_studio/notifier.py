from __future__ import annotations

from dataclasses import dataclass
import json
import mimetypes
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class NotifierConfig:
    telegram_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook: str = ""

    def telegram_token_set(self) -> bool:
        return bool((self.telegram_token or "").strip())

    def telegram_enabled(self) -> bool:
        return bool((self.telegram_token or "").strip() and (self.telegram_chat_id or "").strip())

    def discord_enabled(self) -> bool:
        return bool((self.discord_webhook or "").strip())

    def is_enabled(self) -> bool:
        return self.telegram_enabled() or self.discord_enabled()


def build_multipart_form(
    fields: Dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str = "",
) -> Tuple[bytes, str]:
    """Encode multipart/form-data payload using pure stdlib."""
    boundary = f"----RakRenderForm{uuid.uuid4().hex}"
    ctype = content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    chunks: List[bytes] = []

    for key, val in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(val).encode("utf-8"))
        chunks.append(b"\r\n")

    safe_name = os.path.basename(filename).replace('"', "_")
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'.encode("utf-8")
    )
    chunks.append(f"Content-Type: {ctype}\r\n\r\n".encode("utf-8"))
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))

    body = b"".join(chunks)
    return body, f"multipart/form-data; boundary={boundary}"


def _http_post_json(url: str, payload: Dict[str, Any], timeout: int = 15) -> Dict[str, Any]:
    raw = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        headers={"Content-Type": "application/json", "User-Agent": "RakRender/4.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
        return json.loads(text) if text else {}


def _http_post_raw(url: str, body: bytes, content_type: str, timeout: int = 30) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": content_type, "User-Agent": "RakRender/4.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
        return json.loads(text) if text else {}


def _http_get_json(url: str, timeout: int = 35) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "RakRender/4.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
        return json.loads(text) if text else {}


class RemoteNotifier:
    """Zero-dependency Telegram + Discord notifications, 1-time PIN pairing, and 24/7 bot controller."""

    def __init__(
        self,
        cfg: NotifierConfig,
        status_provider: Optional[Callable[[], str]] = None,
        preview_provider: Optional[Callable[[], Optional[str]]] = None,
        on_start: Optional[Callable[[], str]] = None,
        on_pause: Optional[Callable[[], None]] = None,
        on_resume: Optional[Callable[[], None]] = None,
        on_stop: Optional[Callable[[], None]] = None,
        on_action: Optional[Callable[[str], str]] = None,
        on_paired: Optional[Callable[[str], None]] = None,
        pairing_pin: str = "",
        post_json_fn: Callable[[str, Dict[str, Any]], Dict[str, Any]] = _http_post_json,
        post_raw_fn: Callable[[str, bytes, str], Dict[str, Any]] = _http_post_raw,
        get_json_fn: Callable[[str], Dict[str, Any]] = _http_get_json,
    ) -> None:
        self.cfg = cfg
        self.status_provider = status_provider
        self.preview_provider = preview_provider
        self.on_start = on_start
        self.on_pause = on_pause
        self.on_resume = on_resume
        self.on_stop = on_stop
        self.on_action = on_action
        self.on_paired = on_paired
        self.pairing_pin = (pairing_pin or "").strip()
        self._post_json = post_json_fn
        self._post_raw = post_raw_fn
        self._get_json = get_json_fn
        self._stop_poll = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None
        self._last_update_id: int = 0

    def _tg_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.cfg.telegram_token.strip()}/{method}"

    def validate_bot_token(self) -> Dict[str, Any]:
        """Verify Telegram bot token via getMe without raising."""
        if not self.cfg.telegram_token_set():
            return {"ok": False, "error": "Telegram bot token is empty."}
        try:
            res = self._get_json(self._tg_url("getMe"))
            if res.get("ok") and isinstance(res.get("result"), dict):
                bot = res["result"]
                return {"ok": True, "username": bot.get("username", ""), "first_name": bot.get("first_name", "")}
            return {"ok": False, "error": "Invalid response from Telegram getMe."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def send_message(self, text: str) -> None:
        msg = (text or "").strip()
        if not msg or not self.cfg.is_enabled():
            return
        if self.cfg.telegram_enabled():
            try:
                self._post_json(
                    self._tg_url("sendMessage"),
                    {"chat_id": str(self.cfg.telegram_chat_id).strip(), "text": msg[:4000]},
                )
            except Exception as e:
                print(f"WARN_TELEGRAM={e}", flush=True)
        if self.cfg.discord_enabled():
            try:
                self._post_json(self.cfg.discord_webhook.strip(), {"content": msg[:1950]})
            except Exception as e:
                print(f"WARN_DISCORD={e}", flush=True)

    def send_photo(self, photo_path: str, caption: str = "") -> bool:
        if not self.cfg.is_enabled() or not photo_path or not os.path.isfile(photo_path):
            return False
        with open(photo_path, "rb") as fh:
            raw = fh.read()
        fname = os.path.basename(photo_path)
        sent = False

        if self.cfg.telegram_enabled():
            try:
                body, ctype = build_multipart_form(
                    {"chat_id": str(self.cfg.telegram_chat_id).strip(), "caption": (caption or "")[:1000]},
                    file_field="photo",
                    filename=fname,
                    file_bytes=raw,
                )
                self._post_raw(self._tg_url("sendPhoto"), body, ctype)
                sent = True
            except Exception as e:
                print(f"WARN_TELEGRAM_PHOTO={e}", flush=True)

        if self.cfg.discord_enabled():
            try:
                body, ctype = build_multipart_form(
                    {"payload_json": json.dumps({"content": (caption or "")[:1900]})},
                    file_field="file",
                    filename=fname,
                    file_bytes=raw,
                )
                self._post_raw(self.cfg.discord_webhook.strip(), body, ctype)
                sent = True
            except Exception as e:
                print(f"WARN_DISCORD_PHOTO={e}", flush=True)
        return sent

    def _help_text(self) -> str:
        return (
            "rak-render Telegram Commands:\n"
            "/status — live queue progress, frame count & ETA\n"
            "/start — start the active render queue\n"
            "/pause — pause safely after current frame\n"
            "/resume — resume paused render\n"
            "/stop — cancel active render safely\n"
            "/screenshot — send latest rendered preview frame\n"
            "/action <none|sleep|hibernate|shutdown> — set post-render action\n"
            "/commands — list commands"
        )

    def handle_command(self, cmd_text: str, sender_chat_id: str) -> Optional[str]:
        """Handle interactive Telegram command; strictly restricts commands except /pair <PIN>."""
        parts = (cmd_text or "").strip().split()
        if not parts:
            return None
        cmd = parts[0].split("@")[0].lower()
        arg = parts[1].strip().lower() if len(parts) > 1 else ""
        sender = str(sender_chat_id).strip()

        if cmd == "/pair" and self.pairing_pin:
            if arg == self.pairing_pin and sender:
                self.cfg.telegram_chat_id = sender
                self.pairing_pin = ""
                if self.on_paired:
                    self.on_paired(sender)
                return f"Paired successfully with rak-render! Authorized Chat ID: {sender}\n\n" + self._help_text()
            return "Invalid pairing PIN. Check the active 6-digit PIN in rak-render -> Telegram Settings."

        expected = str(self.cfg.telegram_chat_id or "").strip()
        if not expected or sender != expected:
            return None

        if cmd == "/status":
            return self.status_provider() if self.status_provider else "rak-render is ready."
        if cmd == "/start":
            if self.on_start:
                return self.on_start()
            return self._help_text()
        if cmd in ("/screenshot", "/preview"):
            path = self.preview_provider() if self.preview_provider else None
            if path and os.path.isfile(path):
                self.send_photo(path, caption=f"Latest preview frame: {os.path.basename(path)}")
                return "Latest preview sent."
            return "No preview frame is available yet."
        if cmd == "/pause":
            if self.on_pause:
                self.on_pause()
                return "Pause requested. Render will pause safely after the current frame finishes."
            return "Pause is not available in this mode."
        if cmd == "/resume":
            if self.on_resume:
                self.on_resume()
                return "Render resumed."
            return "Resume is not available in this mode."
        if cmd == "/stop":
            if self.on_stop:
                self.on_stop()
                return "Stop requested. Active render queue will stop safely."
            return "Stop is not available in this mode."
        if cmd == "/action":
            if not self.on_action:
                return "Post-render actions are only available in Desktop mode."
            if arg not in ("none", "sleep", "hibernate", "shutdown"):
                return "Usage: /action none | sleep | hibernate | shutdown"
            return self.on_action(arg)
        if cmd in ("/help", "/commands"):
            return self._help_text()
        return None

    def _poll_loop(self) -> None:
        while not self._stop_poll.is_set():
            try:
                qs = urllib.parse.urlencode({"timeout": 20, "offset": self._last_update_id + 1})
                data = self._get_json(self._tg_url("getUpdates") + "?" + qs)
                for upd in data.get("result", []):
                    uid = int(upd.get("update_id", 0))
                    if uid > self._last_update_id:
                        self._last_update_id = uid
                    msg = upd.get("message") or {}
                    text = msg.get("text") or ""
                    chat_id = str((msg.get("chat") or {}).get("id") or "")
                    if text.startswith("/"):
                        reply = self.handle_command(text, chat_id)
                        if reply:
                            self._post_json(
                                self._tg_url("sendMessage"),
                                {"chat_id": chat_id, "text": reply[:4000]},
                            )
            except Exception:
                time.sleep(3.0)
            if self._stop_poll.is_set():
                break

    def start_bot_polling(self) -> None:
        if not (self.cfg.telegram_enabled() or (self.cfg.telegram_token_set() and bool(self.pairing_pin))):
            return
        if self._poll_thread and self._poll_thread.is_alive():
            return
        self._stop_poll.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

    def stop_bot_polling(self) -> None:
        self._stop_poll.set()

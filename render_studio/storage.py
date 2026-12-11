from __future__ import annotations

import hashlib
import html
import http.cookiejar
import io
import json
import logging
import os
import random
import re
import shutil
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple


class DriveAuthRequiredError(RuntimeError):
    """Raised when Google Drive API access is requested locally without credentials/libraries."""


def md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(4194304), b""):
            h.update(chunk)
    return h.hexdigest()


class StorageBackend:
    """Unified output folder interface across Local Disk and Google Drive."""

    root_ref: str = ""

    def describe(self) -> str:
        return self.root_ref

    def ensure_folder(self, parent_ref: str, name: str) -> str:
        raise NotImplementedError

    def find_folder(self, parent_ref: str, name: str) -> Optional[str]:
        raise NotImplementedError

    def list_files(self, folder_ref: str) -> Dict[str, Dict[str, Any]]:
        raise NotImplementedError

    def upsert_bytes(
        self,
        folder_ref: str,
        filename: str,
        raw_bytes: bytes,
        mime_type: str = "application/octet-stream",
        cached_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def upload_file(
        self,
        folder_ref: str,
        filename: str,
        local_path: str,
        existing_id: Optional[str] = None,
        mime_type: str = "image/png",
        skip_lookup: bool = False,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def download_file(self, file_ref: str, dest_path: str) -> str:
        raise NotImplementedError


class LocalStorage(StorageBackend):
    """Output storage backed by local filesystem (including G:\\My Drive sync folders)."""

    def __init__(self, root_dir: str) -> None:
        self.root_ref = os.path.abspath(os.path.expanduser(root_dir))
        os.makedirs(self.root_ref, exist_ok=True)
        if not os.path.isdir(self.root_ref):
            raise PermissionError(f"Folder tujuan tidak bisa dibuat atau bukan direktori: {self.root_ref}")

    def describe(self) -> str:
        return self.root_ref

    def find_folder(self, parent_ref: str, name: str) -> Optional[str]:
        cand = os.path.join(parent_ref, name)
        return cand if os.path.isdir(cand) else None

    def ensure_folder(self, parent_ref: str, name: str) -> str:
        cand = os.path.join(parent_ref, name)
        os.makedirs(cand, exist_ok=True)
        return cand

    def list_files(self, folder_ref: str) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        if not os.path.isdir(folder_ref):
            return out
        for entry in os.scandir(folder_ref):
            if entry.is_file() and not entry.name.startswith(".tmp_"):
                out[entry.name] = {"id": entry.path, "size": int(entry.stat().st_size)}
        return out

    def upsert_bytes(
        self,
        folder_ref: str,
        filename: str,
        raw_bytes: bytes,
        mime_type: str = "application/octet-stream",
        cached_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        os.makedirs(folder_ref, exist_ok=True)
        dest = cached_id or os.path.join(folder_ref, filename)
        tmp = os.path.join(folder_ref, f".tmp_{filename}")
        with open(tmp, "wb") as fh:
            fh.write(raw_bytes)
        os.replace(tmp, dest)
        return {"id": dest, "size": len(raw_bytes)}

    def upload_file(
        self,
        folder_ref: str,
        filename: str,
        local_path: str,
        existing_id: Optional[str] = None,
        mime_type: str = "image/png",
        skip_lookup: bool = False,
    ) -> Dict[str, Any]:
        os.makedirs(folder_ref, exist_ok=True)
        dest = existing_id or os.path.join(folder_ref, filename)
        if os.path.abspath(local_path) != os.path.abspath(dest):
            tmp = os.path.join(folder_ref, f".tmp_{filename}")
            shutil.copy2(local_path, tmp)
            os.replace(tmp, dest)
        return {"id": dest, "size": os.path.getsize(dest)}

    def download_file(self, file_ref: str, dest_path: str) -> str:
        if os.path.abspath(file_ref) != os.path.abspath(dest_path):
            os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
            tmp = dest_path + ".part"
            shutil.copy2(file_ref, tmp)
            os.replace(tmp, dest_path)
        return dest_path


def _exec_retry(fn: Callable[[], Any], label: str = "drive_api", max_attempts: int = 16) -> Any:
    last_err: Optional[Exception] = None
    for attempt in range(max_attempts):
        try:
            return fn()
        except Exception as e:
            last_err = e
            wait_s = min(70, 4 * (attempt + 1)) + random.uniform(1.0, 4.0)
            print(f"RETRY[{label}] {attempt + 1}/{max_attempts} sleeping {wait_s:.1f}s ({str(e)[:120]})", flush=True)
            time.sleep(wait_s)
    raise RuntimeError(f"{label} failed after {max_attempts} retries: {last_err}")


def _silence_google_client_logs() -> None:
    logging.getLogger("google_auth_httplib2").setLevel(logging.ERROR)
    logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)


def make_colab_drive_service() -> Any:
    import google.auth
    from googleapiclient.discovery import build

    _silence_google_client_logs()
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/drive"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _escape_drive_q(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def ensure_colab_backup_folder(svc: Any, folder_name: str, parent_root_name: str = "BlenderRenderStudio_AutoBackup") -> str:
    q = (
        f"name = '{_escape_drive_q(parent_root_name)}' and 'root' in parents "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    found = _exec_retry(
        lambda: svc.files().list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute(),
        f"find_backup:{parent_root_name}",
    ).get("files", [])
    if found:
        parent_id = found[0]["id"]
    else:
        parent_id = _exec_retry(
            lambda: svc.files().create(
                body={"name": parent_root_name, "mimeType": "application/vnd.google-apps.folder"},
                fields="id",
                supportsAllDrives=True,
            ).execute(),
            f"mkdir_backup:{parent_root_name}",
        )["id"]

    sub_id = _exec_retry(
        lambda: svc.files().create(
            body={"name": folder_name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent_id]},
            fields="id",
            supportsAllDrives=True,
        ).execute(),
        f"mkdir_backup_sub:{folder_name}",
    )["id"]
    return sub_id


class GoogleDriveStorage(StorageBackend):
    """Rate-limit-proof Google Drive API v3 storage backend (Colab or local OAuth)."""

    def __init__(
        self,
        root_folder_id: str,
        service_factory: Callable[[], Any],
        svc: Optional[Any] = None,
        upload_pacing_sec: float = 1.5,
    ) -> None:
        self.root_ref = root_folder_id
        self._service_factory = service_factory
        self.svc = svc if svc is not None else service_factory()
        self.upload_pacing_sec = upload_pacing_sec
        meta = _exec_retry(
            lambda: self.svc.files()
            .get(fileId=root_folder_id, fields="id,name,capabilities(canAddChildren)", supportsAllDrives=True)
            .execute(),
            f"get_out:{root_folder_id}",
        )
        if not meta.get("capabilities", {}).get("canAddChildren", False):
            raise PermissionError(f"Folder Google Drive '{meta.get('name', root_folder_id)}' ({root_folder_id}) read-only.")
        self.folder_name = meta.get("name", root_folder_id)

    def describe(self) -> str:
        return f"gdrive-folder:{self.root_ref} ({self.folder_name})"

    def find_folder(self, parent_ref: str, name: str) -> Optional[str]:
        esc = _escape_drive_q(name)
        q = (
            f"name = '{esc}' and '{parent_ref}' in parents "
            "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = _exec_retry(
            lambda: self.svc.files()
            .list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True)
            .execute(),
            f"find:{name}",
        ).get("files", [])
        return res[0]["id"] if res else None

    def ensure_folder(self, parent_ref: str, name: str) -> str:
        fid = self.find_folder(parent_ref, name)
        if fid:
            return fid
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent_ref]}
        return _exec_retry(
            lambda: self.svc.files().create(body=meta, fields="id", supportsAllDrives=True).execute(),
            f"mkdir:{name}",
        )["id"]

    def list_files(self, folder_ref: str) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        token: Optional[str] = None
        while True:
            tok = token
            res = _exec_retry(
                lambda: self.svc.files()
                .list(
                    q=f"'{folder_ref}' in parents and trashed = false",
                    fields="nextPageToken,files(id,name,size)",
                    pageSize=1000,
                    pageToken=tok,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute(),
                f"ls:{folder_ref}",
            )
            for f in res.get("files", []):
                out[f["name"]] = {"id": f["id"], "size": int(f.get("size", 0))}
            token = res.get("nextPageToken")
            if not token:
                break
        return out

    def upsert_bytes(
        self,
        folder_ref: str,
        filename: str,
        raw_bytes: bytes,
        mime_type: str = "application/octet-stream",
        cached_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        from googleapiclient.http import MediaIoBaseUpload

        esc = _escape_drive_q(filename)

        def _op() -> Dict[str, Any]:
            media = MediaIoBaseUpload(io.BytesIO(raw_bytes), mimetype=mime_type, resumable=False)
            fid = cached_id
            if not fid:
                q = f"name = '{esc}' and '{folder_ref}' in parents and trashed = false"
                found = (
                    self.svc.files()
                    .list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True)
                    .execute()
                    .get("files", [])
                )
                fid = found[0]["id"] if found else None
            if fid:
                return self.svc.files().update(fileId=fid, media_body=media, fields="id", supportsAllDrives=True).execute()
            return (
                self.svc.files()
                .create(body={"name": filename, "parents": [folder_ref]}, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )

        return _exec_retry(_op, f"upsert:{filename}")

    def upload_file(
        self,
        folder_ref: str,
        filename: str,
        local_path: str,
        existing_id: Optional[str] = None,
        mime_type: str = "image/png",
        skip_lookup: bool = False,
    ) -> Dict[str, Any]:
        from googleapiclient.http import MediaFileUpload

        esc = _escape_drive_q(filename)

        def _op() -> Dict[str, Any]:
            svc = self._service_factory()
            media = MediaFileUpload(local_path, mimetype=mime_type, resumable=True)
            if existing_id:
                return svc.files().update(fileId=existing_id, media_body=media, fields="id,size", supportsAllDrives=True).execute()
            if skip_lookup:
                return (
                    svc.files()
                    .create(body={"name": filename, "parents": [folder_ref]}, media_body=media, fields="id,size", supportsAllDrives=True)
                    .execute()
                )
            q = f"name = '{esc}' and '{folder_ref}' in parents and trashed = false"
            found = (
                svc.files()
                .list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True)
                .execute()
                .get("files", [])
            )
            if found:
                return svc.files().update(fileId=found[0]["id"], media_body=media, fields="id,size", supportsAllDrives=True).execute()
            return (
                svc.files()
                .create(body={"name": filename, "parents": [folder_ref]}, media_body=media, fields="id,size", supportsAllDrives=True)
                .execute()
            )

        res = _exec_retry(_op, f"up:{filename}")
        if self.upload_pacing_sec > 0:
            time.sleep(self.upload_pacing_sec)
        return res

    def download_file(self, file_ref: str, dest_path: str) -> str:
        from googleapiclient.http import MediaIoBaseDownload

        os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
        req = self.svc.files().get_media(fileId=file_ref, supportsAllDrives=True)
        tmp = dest_path + ".part"
        with open(tmp, "wb") as fh:
            dl = MediaIoBaseDownload(fh, req, chunksize=16777216)
            done = False
            while not done:
                _, done = _exec_retry(dl.next_chunk, f"dl:{os.path.basename(dest_path)}")
        os.replace(tmp, dest_path)
        return dest_path


def download_drive_file_via_api(
    svc: Any,
    file_id: str,
    dest_path: str,
    progress_cb: Optional[Callable[[int], None]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Download input .blend via Drive API v3 with MD5 cache reuse."""
    from googleapiclient.http import MediaIoBaseDownload

    meta = _exec_retry(
        lambda: svc.files().get(fileId=file_id, fields="id,name,size,md5Checksum", supportsAllDrives=True).execute(),
        f"get_in:{file_id}",
    )
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    exp_md5 = meta.get("md5Checksum", "")
    if os.path.isfile(dest_path) and exp_md5 and md5_file(dest_path) == exp_md5:
        if progress_cb:
            progress_cb(100)
        return dest_path, meta

    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    tmp = dest_path + ".part"
    with open(tmp, "wb") as fh:
        dl = MediaIoBaseDownload(fh, req, chunksize=33554432)
        done, last_p = False, -1
        while not done:
            st, done = _exec_retry(dl.next_chunk, f"dl_in:{file_id}")
            if st and progress_cb:
                pct = int(st.progress() * 100)
                if pct >= last_p + 20 or done:
                    progress_cb(pct)
                    last_p = pct
    os.replace(tmp, dest_path)
    return dest_path, meta


def download_public_gdrive_file(
    file_id: str,
    dest_path: str,
    progress_cb: Optional[Callable[[int], None]] = None,
) -> str:
    """Zero-dependency downloader for public ('Anyone with link') Google Drive files."""
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    headers = {"User-Agent": "Mozilla/5.0"}
    url = f"https://drive.usercontent.google.com/download?id={urllib.parse.quote(file_id)}&export=download&confirm=t"

    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    tmp = dest_path + ".part"

    def _fetch(req_url: str):
        req = urllib.request.Request(req_url, headers=headers)
        return opener.open(req, timeout=60)

    resp = _fetch(url)
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "text/html" in ctype:
        body = resp.read(262144).decode("utf-8", errors="ignore")
        m_action = re.search(r'<form[^>]+action="([^"]+)"', body)
        if m_action:
            action = html.unescape(m_action.group(1))
            inputs = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="([^"]+)"[^>]+value="([^"]*)"', body))
            qs = urllib.parse.urlencode(inputs)
            sep = "&" if "?" in action else "?"
            resp = _fetch(action + sep + qs)
            ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" in ctype:
            raise DriveAuthRequiredError(
                f"File Google Drive '{file_id}' tidak terbuka untuk publik atau butuh login akun Google.\n"
                "Pilihan mudah:\n"
                "1) Render lewat Google Colab (login Google otomatis 1 klik Allow), ATAU\n"
                "2) Set sharing file Drive ke 'Anyone with the link', ATAU\n"
                "3) Buka/taruh file dari Google Drive Desktop (G:\\My Drive\\... / H:\\My Drive\\...)."
            )

    total = int(resp.headers.get("Content-Length") or 0)
    read_bytes, last_p = 0, -1
    with open(tmp, "wb") as fh:
        while True:
            chunk = resp.read(1048576)
            if not chunk:
                break
            fh.write(chunk)
            read_bytes += len(chunk)
            if total > 0 and progress_cb:
                pct = int(read_bytes * 100 / total)
                if pct >= last_p + 20:
                    progress_cb(pct)
                    last_p = pct
    if read_bytes < 64:
        raise RuntimeError(f"Download file Google Drive '{file_id}' menghasilkan ukuran kosong ({read_bytes} B).")
    os.replace(tmp, dest_path)
    if progress_cb:
        progress_cb(100)
    return dest_path


def make_local_drive_service(credentials_dir: Optional[str] = None) -> Any:
    """Create Google Drive API v3 client from ~/.blender-render-studio/token.json."""
    _silence_google_client_logs()
    cred_dir = os.path.expanduser(credentials_dir or "~/.blender-render-studio")
    token_path = os.path.join(cred_dir, "token.json")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as e:
        raise DriveAuthRequiredError(
            "Untuk mengakses Google Drive API langsung dari PC lokal, install dulu opsional Drive helper:\n"
            "  pip install -e \".[gdrive]\"\n"
            "Cara lebih simpel tanpa install apa pun:\n"
            "  - Pakai folder Google Drive Desktop (G:\\My Drive\\... / H:\\My Drive\\...), ATAU\n"
            "  - Render langsung lewat Google Colab GPU."
        ) from e

    if not os.path.isfile(token_path):
        raise DriveAuthRequiredError(
            f"Token Google Drive lokal belum ada ({token_path}).\n"
            "Pilih salah satu:\n"
            "1) Pakai folder Google Drive Desktop di Explorer (G:\\My Drive\\... / H:\\My Drive\\...) — langsung jalan tanpa setup OAuth,\n"
            "2) Jalankan render di Google Colab GPU (login otomatis 1 klik Allow), atau\n"
            "3) Jalankan `python -m render_studio.cli auth-drive --client-secret <path>` sekali saja."
        )

    scopes = ["https://www.googleapis.com/auth/drive"]
    creds = Credentials.from_authorized_user_file(token_path, scopes)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            with open(token_path, "w", encoding="utf-8") as fh:
                fh.write(creds.to_json())
        else:
            raise DriveAuthRequiredError(
                "Token Google Drive lokal sudah kedaluwarsa. Jalankan ulang `python -m render_studio.cli auth-drive`."
            )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def authorize_local_drive(client_secret_path: Optional[str] = None, credentials_dir: Optional[str] = None) -> str:
    """Run one-time OAuth browser flow to cache Drive token locally."""
    cred_dir = os.path.expanduser(credentials_dir or "~/.blender-render-studio")
    os.makedirs(cred_dir, exist_ok=True)
    secret_dest = os.path.join(cred_dir, "client_secret.json")
    token_path = os.path.join(cred_dir, "token.json")

    if client_secret_path:
        src = os.path.abspath(os.path.expanduser(client_secret_path))
        if not os.path.isfile(src):
            raise FileNotFoundError(f"File client_secret tidak ditemukan: {src}")
        if os.path.abspath(src) != os.path.abspath(secret_dest):
            shutil.copy2(src, secret_dest)

    if not os.path.isfile(secret_dest):
        raise FileNotFoundError(
            f"File OAuth client_secret.json belum ditemukan di {secret_dest}.\n"
            "Berikan path via `--client-secret C:\\path\\client_secret.json`, atau gunakan folder G:\\My Drive\\... / Google Colab saja."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(secret_dest, ["https://www.googleapis.com/auth/drive"])
    creds = flow.run_local_server(port=0)
    with open(token_path, "w", encoding="utf-8") as fh:
        fh.write(creds.to_json())
    return token_path


def find_drive_bridge_folder(svc: Any, folder_name: str = "BlenderRenderStudio_Bridge") -> Optional[str]:
    """Find the desktop bridge folder in Google Drive (preferring writable folders)."""
    esc = _escape_drive_q(folder_name)
    q = f"name = '{esc}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    files = _exec_retry(
        lambda: svc.files()
        .list(
            q=q,
            orderBy="modifiedTime desc",
            fields="files(id,name,modifiedTime,capabilities(canAddChildren))",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute(),
        f"find_bridge:{folder_name}",
    ).get("files", [])
    if not files:
        return None
    for f in files:
        if f.get("capabilities", {}).get("canAddChildren", False):
            return str(f["id"])
    return str(files[0]["id"])


def resolve_drive_rel_path(
    svc: Any,
    root_folder_id: str,
    rel_path: str,
    expect_folder: bool = False,
    create_missing_folders: bool = False,
) -> Optional[Dict[str, Any]]:
    """Walk a slash-separated relative path under root_folder_id on Google Drive."""
    parts = [p.strip() for p in (rel_path or "").replace("\\", "/").split("/") if p.strip()]
    if not parts:
        return {"id": root_folder_id, "name": ""} if expect_folder else None

    parent = root_folder_id
    for idx, seg in enumerate(parts):
        is_last = idx == len(parts) - 1
        want_dir = (not is_last) or expect_folder
        esc = _escape_drive_q(seg)
        mime_clause = (
            "and mimeType = 'application/vnd.google-apps.folder' "
            if want_dir
            else "and mimeType != 'application/vnd.google-apps.folder' "
        )
        q = f"name = '{esc}' and '{parent}' in parents {mime_clause}and trashed = false"
        found = _exec_retry(
            lambda q=q: svc.files()
            .list(
                q=q,
                orderBy="modifiedTime desc",
                fields="files(id,name,size,md5Checksum,modifiedTime)",
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute(),
            f"resolve_seg:{seg}",
        ).get("files", [])
        if found:
            cur = found[0]
            if is_last:
                return cur
            parent = cur["id"]
        elif want_dir and create_missing_folders:
            meta = {"name": seg, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]}
            created = _exec_retry(
                lambda meta=meta: svc.files().create(body=meta, fields="id,name", supportsAllDrives=True).execute(),
                f"mkdir_seg:{seg}",
            )
            if is_last:
                return created
            parent = created["id"]
        else:
            return None
    return None


def wait_for_drive_synced_file(
    svc: Any,
    root_folder_id: str,
    rel_path: str,
    expected_size: int = 0,
    expected_md5: str = "",
    timeout_sec: int = 900,
    poll_sec: float = 5.0,
) -> Dict[str, Any]:
    """Poll Google Drive until a file staged by Drive Desktop finishes syncing."""
    deadline = time.time() + max(1.0, float(timeout_sec))
    announced = False
    exp_md5_low = (expected_md5 or "").strip().lower()
    while True:
        meta = resolve_drive_rel_path(svc, root_folder_id, rel_path, expect_folder=False, create_missing_folders=False)
        if meta:
            actual_sz = int(meta.get("size") or 0)
            actual_md5 = str(meta.get("md5Checksum") or "").strip().lower()
            size_ok = expected_size <= 0 or actual_sz == expected_size
            md5_ok = (not exp_md5_low) or (not actual_md5) or (actual_md5 == exp_md5_low)
            if size_ok and md5_ok:
                return meta
        if time.time() >= deadline:
            raise TimeoutError(
                f"Waktu tunggu sinkronisasi Google Drive Desktop habis ({timeout_sec}s) untuk '{rel_path}'. "
                "Pastikan aplikasi Google Drive Desktop di PC sedang aktif & selesai mengunggah."
            )
        if not announced:
            print(
                f"[AUTO_BRIDGE] Menunggu sinkronisasi Google Drive Desktop untuk '{rel_path}'...",
                flush=True,
            )
            announced = True
        time.sleep(poll_sec)


def read_drive_json_file(svc: Any, root_folder_id: str, filename: str) -> Optional[Dict[str, Any]]:
    """Read and parse a JSON file directly inside root_folder_id on Google Drive."""
    meta = resolve_drive_rel_path(svc, root_folder_id, filename, expect_folder=False, create_missing_folders=False)
    if not meta:
        return None
    raw = _exec_retry(
        lambda: svc.files().get_media(fileId=meta["id"], supportsAllDrives=True).execute(),
        f"read_json:{filename}",
    )
    text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    obj = json.loads(text)
    return obj if isinstance(obj, dict) else None


def get_owned_drive_parent_id(svc: Any, folder_id: str) -> Optional[str]:
    """Return parent folder ID (or 'root') if folder_id is owned by the active Drive user."""
    meta = _exec_retry(
        lambda: svc.files()
        .get(fileId=folder_id, fields="id,parents,ownedByMe", supportsAllDrives=True)
        .execute(),
        f"get_parent:{folder_id}",
    )
    if not bool(meta.get("ownedByMe")):
        return None
    parents = meta.get("parents") or []
    return str(parents[0]) if parents else "root"


def upsert_drive_json_file(
    svc: Any,
    root_folder_id: str,
    rel_path: str,
    payload: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Create or update a JSON file at rel_path inside root_folder_id on Google Drive."""
    parts = [p.strip() for p in (rel_path or "").replace("\\", "/").split("/") if p.strip()]
    if not parts:
        return None
    fname = parts[-1]
    dir_rel = "/".join(parts[:-1])
    if dir_rel:
        dir_meta = resolve_drive_rel_path(
            svc, root_folder_id, dir_rel, expect_folder=True, create_missing_folders=True
        )
        if not dir_meta or not dir_meta.get("id"):
            return None
        target_dir_id = str(dir_meta["id"])
    else:
        target_dir_id = root_folder_id
    raw_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    store = GoogleDriveStorage(target_dir_id, lambda: svc, svc=svc, upload_pacing_sec=0.0)
    return store.upsert_bytes(target_dir_id, fname, raw_bytes, "application/json")

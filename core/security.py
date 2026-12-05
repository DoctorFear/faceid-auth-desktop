import os
import sys
import json
import hmac
import time
import hashlib
import secrets
import logging
import tempfile
import threading
from dataclasses import dataclass
from typing import Optional, Dict, Tuple

from core.fhs import get_fhs_path

_sec_logger = logging.getLogger("faceid.security")


@dataclass
class LockoutStatus:
    is_locked: bool
    remaining_seconds: float
    consecutive_failures: int
    reason: str


class RateLimiter:
    """
    Co che Chong vet can (Anti-Brute-Force & Rate Limiting) cho FaceID Daemon:
    - Theo doi so lan xac thuc that bai tren tung user (Per-User Lockout).
    - Sau max_failures (mac dinh 3-5 lan) that bai lien tiep: Khoa FaceID cua user trong lockout_duration_sec (30-60 giay).
    - Chong tan cong tu choi dich vu (DoS Flood Protection) tren Unix Domain Socket: Gioi han tan so goi tin tu client.
    - Thread-safe: Dung threading.Lock() dong bo hoa giua cac tien trinh worker.
    """

    def __init__(
        self,
        max_failures: int = 3,
        lockout_duration_sec: float = 45.0,
        flood_window_sec: float = 1.0,
        max_requests_per_window: int = 5
    ):
        self.max_failures = max_failures
        self.lockout_duration_sec = lockout_duration_sec
        self.flood_window_sec = flood_window_sec
        self.max_requests_per_window = max_requests_per_window

        self._lock = threading.Lock()
        # Per-user state: user -> {"failures": int, "locked_until": float, "last_attempt": float}
        self._user_states: Dict[str, dict] = {}
        # Per-peer request timestamps for flood/DoS detection (tranh DoS cheo giua cac client)
        self._peer_histories: Dict[str, list[float]] = {}
                
    #Chặn đứng hành vi spam request làm lag / tràn CPU máy tính.
    def check_flood_attack(self, peer_id: Optional[str] = None) -> bool:
        """Kiem tra DoS Flood theo tung peer_id: Neu 1 client gui qua nhieu request trong 1 giay -> Chan rieng client do."""
        now = time.time()
        key = str(peer_id) if peer_id is not None else "global"
        with self._lock:
            hist = [t for t in self._peer_histories.get(key, ()) if now - t < self.flood_window_sec]
            if len(hist) >= self.max_requests_per_window:
                self._peer_histories[key] = hist
                return True  # Flood detected for this peer!
            hist.append(now)
            self._peer_histories[key] = hist

            # Don dep cac peer cu het han de tranh phinh RAM
            if len(self._peer_histories) > 64:
                stale = [
                    k for k, ts_list in self._peer_histories.items()
                    if not ts_list or (now - ts_list[-1] >= self.flood_window_sec)
                ]
                for k in stale:
                    del self._peer_histories[k]
            return False

    def get_lockout_status(self, user: str) -> LockoutStatus:
        """Kiem tra xem user hien tai co dang bi khoa xac thuc FaceID khong."""
        now = time.time()
        with self._lock:
            state = self._user_states.get(user)
            if not state:
                return LockoutStatus(
                    is_locked=False,
                    remaining_seconds=0.0,
                    consecutive_failures=0,
                    reason="OK"
                )

            locked_until = state.get("locked_until", 0.0)
            if now < locked_until:
                remaining = round(locked_until - now, 1)
                return LockoutStatus(
                    is_locked=True,
                    remaining_seconds=remaining,
                    consecutive_failures=state.get("failures", 0),
                    reason=f"Tai khoan '{user}' tam khoa FaceID do fail qua {self.max_failures} lan. Thu lai sau {remaining}s hoac dung password."
                )

            # Neu het thoi gian khoa, mo khoa nhung giu so failures o nguong an toan
            if locked_until > 0.0 and now >= locked_until:
                state["locked_until"] = 0.0
                state["failures"] = max(0, self.max_failures - 1)

            return LockoutStatus(
                is_locked=False,
                remaining_seconds=0.0,
                consecutive_failures=state.get("failures", 0),
                reason="OK"
            )

    def record_failure(self, user: str) -> LockoutStatus:
        """Ghi nhan 1 lan xac thuc that bai. Neu vuot qua max_failures, bat dau dem nguoc Lockout."""
        now = time.time()
        with self._lock:
            if user not in self._user_states:
                self._user_states[user] = {"failures": 0, "locked_until": 0.0, "last_attempt": now}

            state = self._user_states[user]
            state["failures"] += 1
            state["last_attempt"] = now

            if state["failures"] >= self.max_failures:
                state["locked_until"] = now + self.lockout_duration_sec
                remaining = self.lockout_duration_sec
                return LockoutStatus(
                    is_locked=True,
                    remaining_seconds=remaining,
                    consecutive_failures=state["failures"],
                    reason=f"Tai khoan '{user}' bi khoa FaceID trong {self.lockout_duration_sec}s do fail lien tiep {state['failures']} lan."
                )

            return LockoutStatus(
                is_locked=False,
                remaining_seconds=0.0,
                consecutive_failures=state["failures"],
                reason=f"Xac thuc that bai ({state['failures']}/{self.max_failures} lan cho phep)."
            )

    def record_success(self, user: str) -> None:
        """Xac thuc thanh cong -> Reset bo dem that bai ve 0."""
        with self._lock:
            if user in self._user_states:
                self._user_states[user] = {
                    "failures": 0,
                    "locked_until": 0.0,
                    "last_attempt": time.time()
                }

    def reset_user(self, user: str) -> None:
        """Quan tri vien hoac PAM reset trang thai cua user."""
        with self._lock:
            if user in self._user_states:
                del self._user_states[user]


# ==============================================================================
# TEMPLATE INTEGRITY PROTECTION (HMAC-SHA256 + Windows DPAPI / Linux 0600 Key)
# Chong trao doi, chen file .npy gia mao (VD: dan Bao.npy doi ten thanh Son.npy)
# ==============================================================================

_MANIFEST_LOCK = threading.Lock()
_MANIFEST_FILENAME = ".manifest.json"


def _dpapi_protect(data: bytes) -> Optional[bytes]:
    """Ma hoa khoa bi mat bang Windows DPAPI (CRYPTPROTECT_LOCAL_MACHINE)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = DATA_BLOB(len(data), buf)
        blob_out = DATA_BLOB()
        CRYPTPROTECT_LOCAL_MACHINE = 0x4
        CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None,
            CRYPTPROTECT_LOCAL_MACHINE | CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        ):
            try:
                return ctypes.string_at(blob_out.pbData, blob_out.cbData)
            finally:
                kernel32.LocalFree(blob_out.pbData)
    except Exception as e:
        _sec_logger.debug(f"DPAPI protect fallback: {e}")
    return None


def _dpapi_unprotect(blob: bytes) -> Optional[bytes]:
    """Giai ma khoa bi mat bang Windows DPAPI."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(blob, len(blob))
        blob_in = DATA_BLOB(len(blob), buf)
        blob_out = DATA_BLOB()
        CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        ):
            try:
                return ctypes.string_at(blob_out.pbData, blob_out.cbData)
            finally:
                kernel32.LocalFree(blob_out.pbData)
    except Exception as e:
        _sec_logger.debug(f"DPAPI unprotect fallback: {e}")
    return None


def _get_hmac_key_path() -> str:
    """Duong dan luu khoa bi mat HMAC tach biet khoi thu muc data/embeddings/."""
    if sys.platform == "win32":
        base = os.environ.get("PROGRAMDATA") or os.environ.get("LOCALAPPDATA") or os.path.dirname(get_fhs_path("config.json", category="config"))
        candidate = os.path.join(base, "BaymaxFaceID", "template.key")
        try:
            os.makedirs(os.path.dirname(candidate), exist_ok=True)
            # Kiem tra quyen ghi
            test_dir = os.path.dirname(candidate)
            if os.access(test_dir, os.W_OK):
                return candidate
        except OSError:
            pass
        local_base = os.environ.get("LOCALAPPDATA") or os.path.dirname(get_fhs_path("config.json", category="config"))
        return os.path.join(local_base, "BaymaxFaceID", "template.key")
    return get_fhs_path(".template.key", category="config")


def _get_or_create_template_hmac_key() -> bytes:
    """Doc hoac khoi tao khoa HMAC 32-byte (DPAPI tren Windows, chmod 0600 tren Linux)."""
    key_path = _get_hmac_key_path()
    if os.path.exists(key_path):
        try:
            with open(key_path, "rb") as f:
                raw = f.read()
            if sys.platform == "win32" and raw.startswith(b"DPAPI:"):
                dec = _dpapi_unprotect(raw[6:])
                if dec and len(dec) == 32:
                    return dec
            if len(raw) == 32:
                return raw
        except Exception as e:
            _sec_logger.warning(f"Loi doc khoa HMAC tai {key_path}: {e}")

    key = secrets.token_bytes(32)
    os.makedirs(os.path.dirname(os.path.abspath(key_path)), exist_ok=True)
    payload = key
    if sys.platform == "win32":
        protected = _dpapi_protect(key)
        if protected:
            payload = b"DPAPI:" + protected

    with open(key_path, "wb") as f:
        f.write(payload)
    if sys.platform != "win32":
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    return key


def _resolve_emb_root(filepath: str, emb_root: Optional[str] = None) -> str:
    if emb_root:
        return os.path.abspath(emb_root)
    abs_fp = os.path.abspath(filepath)
    parent = os.path.dirname(abs_fp)
    if os.path.basename(parent).lower() == "masked":
        return os.path.dirname(parent)
    return parent


def _manifest_rel_key(filepath: str, emb_root: str) -> str:
    rel = os.path.relpath(os.path.abspath(filepath), os.path.abspath(emb_root))
    return rel.replace("\\", "/")


def _compute_file_hmac(filepath: str, rel_key: str, key: bytes) -> str:
    """Tinh HMAC-SHA256 gan chat (ten_file_tuong_doi + noi_dung_file) de chong doi ten Bao.npy -> Son.npy."""
    mac = hmac.new(key, digestmod=hashlib.sha256)
    mac.update(rel_key.lower().encode("utf-8"))
    mac.update(b":")
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            mac.update(chunk)
    return mac.hexdigest()


def _load_manifest(emb_root: str) -> Dict[str, str]:
    manifest_path = os.path.join(emb_root, _MANIFEST_FILENAME)
    if not os.path.exists(manifest_path):
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception as e:
        _sec_logger.warning(f"Loi doc manifest {manifest_path}: {e}")
    return {}


def _save_manifest_atomic(emb_root: str, manifest: Dict[str, str]) -> None:
    os.makedirs(emb_root, exist_ok=True)
    manifest_path = os.path.join(emb_root, _MANIFEST_FILENAME)
    fd, tmp_path = tempfile.mkstemp(dir=emb_root, suffix=".manifest.tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o640)
            except OSError:
                pass
        os.replace(tmp_path, manifest_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def sign_embedding_file(filepath: str, emb_root: Optional[str] = None) -> str:
    """Ky HMAC-SHA256 cho mot file template .npy va cap nhat .manifest.json."""
    root = _resolve_emb_root(filepath, emb_root)
    rel_key = _manifest_rel_key(filepath, root)
    with _MANIFEST_LOCK:
        key = _get_or_create_template_hmac_key()
        sig = _compute_file_hmac(filepath, rel_key, key)
        manifest = _load_manifest(root)
        manifest[rel_key] = sig
        _save_manifest_atomic(root, manifest)
        return sig


def remove_embedding_signature(filepath: str, emb_root: Optional[str] = None) -> None:
    """Xoa chu ky khoi .manifest.json khi xoa nguoi dung."""
    root = _resolve_emb_root(filepath, emb_root)
    rel_key = _manifest_rel_key(filepath, root)
    with _MANIFEST_LOCK:
        manifest = _load_manifest(root)
        if rel_key in manifest:
            del manifest[rel_key]
            _save_manifest_atomic(root, manifest)


def verify_embedding_file(filepath: str, emb_root: Optional[str] = None) -> Tuple[bool, str]:
    """
    Xac minh tinh toan ven cua file template .npy:
    - Tu choi file chua duoc ky trong .manifest.json (VD: dan them Bao.npy tu ngoai vao).
    - Tu choi file bi doi ten hoac sua noi dung (VD: doi ten Bao.npy -> Son.npy).
    """
    if not os.path.exists(filepath):
        return False, "File template khong ton tai"
    root = _resolve_emb_root(filepath, emb_root)
    rel_key = _manifest_rel_key(filepath, root)
    with _MANIFEST_LOCK:
        manifest = _load_manifest(root)
        expected_sig = manifest.get(rel_key)
        if not expected_sig:
            return False, f"Template '{rel_key}' chua duoc ky xac thuc (nghi ngo file chen trai phep)"
        key = _get_or_create_template_hmac_key()
        actual_sig = _compute_file_hmac(filepath, rel_key, key)
        if not hmac.compare_digest(actual_sig, expected_sig):
            return False, f"Chu ky HMAC cua '{rel_key}' KHONG KHOP (nghi ngo bi trao doi / chinh sua)"
        return True, "OK"


def bootstrap_embeddings_manifest(emb_root: Optional[str] = None) -> int:
    """Ky cac file .npy hop le hien co (chi dung khi khoi tao manifest lan dau)."""
    root = os.path.abspath(emb_root or get_fhs_path("embeddings", category="data"))
    if not os.path.isdir(root):
        return 0
    count = 0
    for dirpath, _, filenames in os.walk(root):
        for fname in sorted(filenames):
            if fname.endswith(".npy"):
                sign_embedding_file(os.path.join(dirpath, fname), emb_root=root)
                count += 1
    return count


_IPC_TOKEN_LOCK = threading.Lock()


def get_or_create_ipc_token() -> str:
    """Lay hoac tao IPC shared secret (32-byte hex) bao ve cac lenh quan tri/auth qua loopback."""
    with _IPC_TOKEN_LOCK:
        if sys.platform == "win32":
            base_dir = os.path.dirname(_get_hmac_key_path())
            token_path = os.path.join(base_dir, "ipc.key")
        else:
            token_path = get_fhs_path(".ipc.key", category="config")

        if os.path.exists(token_path):
            try:
                with open(token_path, "rb") as f:
                    raw = f.read()
                if sys.platform == "win32" and raw.startswith(b"DPAPI:"):
                    dec = _dpapi_unprotect(raw[6:])
                    if dec and len(dec) == 32:
                        return dec.hex()
                if len(raw) == 32:
                    return raw.hex()
            except Exception as e:
                _sec_logger.warning(f"Loi doc IPC token tai {token_path}: {e}")

        token_bytes = secrets.token_bytes(32)
        os.makedirs(os.path.dirname(os.path.abspath(token_path)), exist_ok=True)
        payload = token_bytes
        if sys.platform == "win32":
            protected = _dpapi_protect(token_bytes)
            if protected:
                payload = b"DPAPI:" + protected

        with open(token_path, "wb") as f:
            f.write(payload)
        if sys.platform != "win32":
            try:
                os.chmod(token_path, 0o600)
            except OSError:
                pass
        return token_bytes.hex()


_CONFIG_MANIFEST_LOCK = threading.Lock()
_CONFIG_MANIFEST_FILENAME = ".config_manifest.json"


def _load_config_manifest(cfg_dir: str) -> Dict[str, str]:
    manifest_path = os.path.join(cfg_dir, _CONFIG_MANIFEST_FILENAME)
    if not os.path.exists(manifest_path):
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except Exception as e:
        _sec_logger.warning(f"Loi doc config manifest {manifest_path}: {e}")
    return {}


def _save_config_manifest_atomic(cfg_dir: str, manifest: Dict[str, str]) -> None:
    os.makedirs(cfg_dir, exist_ok=True)
    manifest_path = os.path.join(cfg_dir, _CONFIG_MANIFEST_FILENAME)
    fd, tmp_path = tempfile.mkstemp(dir=cfg_dir, suffix=".cfgmanifest.tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        if sys.platform != "win32":
            try:
                os.chmod(tmp_path, 0o640)
            except OSError:
                pass
        os.replace(tmp_path, manifest_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def sign_config_file(filepath: str) -> str:
    """Ky HMAC-SHA256 cho file cau hinh (config.json / policy.json) va cap nhat .config_manifest.json."""
    abs_fp = os.path.realpath(filepath)
    cfg_dir = os.path.dirname(abs_fp)
    rel_key = os.path.basename(abs_fp)
    with _CONFIG_MANIFEST_LOCK:
        key = _get_or_create_template_hmac_key()
        sig = _compute_file_hmac(abs_fp, rel_key, key)
        manifest = _load_config_manifest(cfg_dir)
        manifest[rel_key] = sig
        _save_config_manifest_atomic(cfg_dir, manifest)
        return sig


def verify_config_file(filepath: str) -> Tuple[bool, str]:
    """Xac minh tinh toan ven HMAC-SHA256 cua file cau hinh (config.json / policy.json)."""
    if not os.path.exists(filepath):
        return False, "File cau hinh khong ton tai"
    abs_fp = os.path.realpath(filepath)
    cfg_dir = os.path.dirname(abs_fp)
    manifest_path = os.path.join(cfg_dir, _CONFIG_MANIFEST_FILENAME)
    if not os.path.exists(manifest_path):
        return True, "Chua khoi tao config manifest"
    rel_key = os.path.basename(abs_fp)
    with _CONFIG_MANIFEST_LOCK:
        manifest = _load_config_manifest(cfg_dir)
        expected_sig = manifest.get(rel_key)
        if not expected_sig:
            return False, f"File '{rel_key}' chua co chu ky trong .config_manifest.json"
        key = _get_or_create_template_hmac_key()
        actual_sig = _compute_file_hmac(abs_fp, rel_key, key)
        if not hmac.compare_digest(actual_sig, expected_sig):
            return False, f"Chu ky HMAC cua '{rel_key}' KHONG KHOP (nghi ngo bi sua doi trai phep)"
        return True, "OK"

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import hmac
import json
import time
import socket
import logging
import threading
import hashlib
from typing import Optional, Tuple
import numpy as np

from core.security import RateLimiter, LockoutStatus, get_or_create_ipc_token, sign_config_file, verify_config_file
from core.fhs import validate_username, get_fhs_path
from platforms.linux.camera import LinuxCameraManager, CameraBusyError, CameraDeviceError, VirtualCameraDetectedError
from core.detector import YuNetDetector
from core.fiqa import FaceQualityAssessor
from core.anti_spoof import MiniFASNetDetector
from core.embedder import ArcFaceEmbedder
from core.liveness import ChallengeResponseDetector, ActionType, MASK_SAFE_ACTIONS, warmup_mp_hands
from core.mask_utils import detect_face_mask, refine_eye_landmarks, warmup_face_mesh, MaskStateSmoother
from core.fusion import MultiModalFusionEngine
from core.constants import (
    MIN_FACE_SIZE_PX,
    STRICT_FRONTAL_MAX_YAW,
    STRICT_FRONTAL_MAX_PITCH,
    FRONTAL_STREAK_REQUIRED,
    POSE_RETURN_MAX_DYAW,
    POSE_RETURN_MAX_DPITCH,
    PAD_REAL_THRESHOLD,
    MOIRE_PASSIVE_PENALTY,
    MOIRE_FIQA_PENALTY,
    LOW_FIQA_PENALTY,
    TOP1_TEMPLATE_WEIGHT,
    TOP2_TEMPLATE_WEIGHT,
    DEFAULT_SIM_THRESHOLD,
    DEFAULT_DECISION_THRESHOLD,
    DEFAULT_VERIFY_TIMEOUT_SEC,
    POST_LIVENESS_WINDOW_SEC,
    DEFAULT_MAX_FAILURES,
    DEFAULT_LOCKOUT_SEC,
    DEFAULT_ALLOW_MASKED_FACE,
    MASK_DETECT_THRESHOLD,
    MASKED_SIM_OFFSET,
    MASKED_DECISION_OFFSET,
    MASKED_MIN_SIM_THRESHOLD,
    MASKED_MIN_DECISION_THRESHOLD,
    MASKED_PAD_BOOST,
)
from scripts.enroll import load_user_templates, load_all_enrolled_templates, load_all_enrolled_masked_templates

def _setup_daemon_logging() -> logging.Logger:
    """Dam bao Daemon luon ghi log UTF-8 vao daemon.log du chay tu faceidctl, Registry Run hay Task Scheduler."""
    fmt = "%(asctime)s [%(levelname)s] [FaceID-Daemon] %(message)s"
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    log_path = get_fhs_path(os.path.join("daemon", "daemon.log"), category="data")
    try:
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        has_file_handler = any(
            isinstance(h, logging.FileHandler) and os.path.abspath(getattr(h, "baseFilename", "")) == os.path.abspath(log_path)
            for h in root_logger.handlers
        )
        if not has_file_handler:
            fh = logging.FileHandler(log_path, mode="a", encoding="utf-8")
            fh.setFormatter(logging.Formatter(fmt))
            root_logger.addHandler(fh)
    except Exception:
        pass
    if sys.stderr is not None and not any(type(h) is logging.StreamHandler for h in root_logger.handlers):
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(logging.Formatter(fmt))
        root_logger.addHandler(sh)
    return logging.getLogger("faceid.daemon")


logger = _setup_daemon_logging()

DEFAULT_SOCKET_PATH = "/run/faceid/faceid.sock" if sys.platform != "win32" else "data/faceid.sock"


def verify_file_sha256(filepath: str, expected_hash: str) -> bool:
    """Xac minh tinh toan ven (Tamper Protection) cua file model ONNX qua SHA256."""
    if not os.path.exists(filepath):
        logger.error(f"[!] Khong tim thay file model: {filepath}")
        return False
    sha256 = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            sha256.update(chunk)
    actual_hash = sha256.hexdigest().lower()
    return actual_hash == expected_hash.lower()


def _get_windows_tcp_peer_pid(sock: socket.socket) -> int:
    """Tra PID thuc te cua tien trinh client dang noi vao TCP loopback tren Windows qua GetExtendedTcpTable."""
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        peer_ip, peer_port = sock.getpeername()[:2]
        local_ip, local_port = sock.getsockname()[:2]
        if peer_ip != "127.0.0.1" or local_ip != "127.0.0.1":
            return 0

        AF_INET = 2
        TCP_TABLE_OWNER_PID_CONNECTIONS = 4
        LOOPBACK_ADDR = 0x0100007F  # 127.0.0.1 (network byte order on little-endian)

        class MIB_TCPROW_OWNER_PID(ctypes.Structure):
            _fields_ = [
                ("dwState", wintypes.DWORD),
                ("dwLocalAddr", wintypes.DWORD),
                ("dwLocalPort", wintypes.DWORD),
                ("dwRemoteAddr", wintypes.DWORD),
                ("dwRemotePort", wintypes.DWORD),
                ("dwOwningPid", wintypes.DWORD),
            ]

        iphlpapi = ctypes.windll.iphlpapi
        size = wintypes.DWORD(0)
        # Lan 1: lay kich thuoc buffer can thiet
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if size.value == 0:
            return 0

        buf = ctypes.create_string_buffer(size.value)
        ret = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if ret != 0:
            return 0

        num_entries = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
        row_size = ctypes.sizeof(MIB_TCPROW_OWNER_PID)
        offset = ctypes.sizeof(wintypes.DWORD)

        for i in range(num_entries):
            row = MIB_TCPROW_OWNER_PID.from_buffer(buf, offset + i * row_size)
            if row.dwLocalAddr == LOOPBACK_ADDR and row.dwRemoteAddr == LOOPBACK_ADDR:
                r_local_port = socket.ntohs(row.dwLocalPort & 0xFFFF)
                r_remote_port = socket.ntohs(row.dwRemotePort & 0xFFFF)
                # Phia client: local_port == peer_port va remote_port == server local_port
                if r_local_port == peer_port and r_remote_port == local_port:
                    return int(row.dwOwningPid)
    except Exception as e:
        logger.debug(f"Khong the tra TCP peer PID tren Windows: {e}")
    return 0


def _get_windows_process_info(pid: int) -> Tuple[str, str, bool]:
    """Lay (ten_exe_thuong, duong_dan_day_du_thuong, access_denied) cua PID tren Windows."""
    if sys.platform != "win32" or pid <= 0:
        return "", "", False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    ERROR_ACCESS_DENIED = 5
    full_path = ""
    access_denied = False
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h_proc:
        try:
            buf_len = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_len.value)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(buf_len)):
                full_path = buf.value
        finally:
            kernel32.CloseHandle(h_proc)
    else:
        access_denied = (kernel32.GetLastError() == ERROR_ACCESS_DENIED)

    if full_path:
        return os.path.basename(full_path).lower(), os.path.normcase(os.path.abspath(full_path)), False

    # Fallback cho tien trinh SYSTEM (vd: LogonUI.exe) khi Daemon chay o quyen user thuong
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap and snap != INVALID_HANDLE_VALUE:
            try:
                pe = PROCESSENTRY32W()
                pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
                    while True:
                        if pe.th32ProcessID == pid:
                            return pe.szExeFile.lower(), "", access_denied
                        if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                            break
            finally:
                kernel32.CloseHandle(snap)
    except Exception as e:
        logger.debug(f"Toolhelp32 fallback error cho PID {pid}: {e}")
    return "", "", access_denied


def _is_windows_peer_allowed(peer_pid: int) -> Tuple[bool, str, bool]:
    """
    Xac minh tien trinh goi IPC tren Windows -> (allowed, reason, is_logonui):
    - LogonUI.exe: Bat buoc duong dan C:\\Windows\\System32\\LogonUI.exe (hoac bi chan OpenProcess do quyen SYSTEM).
    - python.exe / pythonw.exe: Cung moi truong thuc thi voi Daemon (se kiem tra them ipc_token cho lenh quan tri/auth).
    - Chan cac tien trinh la (PowerShell, curl, trinh duyet, tool gia mao...).
    """
    if peer_pid <= 0:
        return False, "Khong xac dinh duoc PID client", False
    if peer_pid == os.getpid():
        return True, "self", False

    exe_name, full_path, access_denied = _get_windows_process_info(peer_pid)
    if exe_name == "logonui.exe":
        expected_logonui = os.path.normcase(
            os.path.abspath(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "LogonUI.exe"))
        )
        if full_path:
            if full_path == expected_logonui:
                return True, "LogonUI.exe (System32 verified)", True
            return False, f"Tu choi gia mao LogonUI.exe ngoai System32: {full_path}", False
        if access_denied:
            return True, "LogonUI.exe (SYSTEM-protected)", True
        return False, "Khong xac minh duoc duong dan LogonUI.exe", False

    if exe_name in ("python.exe", "pythonw.exe") and full_path:
        allowed_dirs = {
            os.path.normcase(os.path.dirname(os.path.abspath(sys.executable))),
            os.path.normcase(os.path.abspath(sys.base_prefix)),
            os.path.normcase(os.path.dirname(os.path.realpath(sys.executable))),
        }
        peer_exe_dir = os.path.normcase(os.path.dirname(full_path))
        if peer_exe_dir in allowed_dirs:
            return True, f"{exe_name} (trusted)", False

    if getattr(sys, "frozen", False) and exe_name in ("baymaxdashboard.exe", "baymaxdaemon.exe") and full_path:
        app_dir = os.path.normcase(os.path.dirname(os.path.abspath(sys.executable)))
        if os.path.normcase(os.path.dirname(full_path)) == app_dir:
            return True, f"{exe_name} (installed app)", False

    return False, f"Tien trinh khong duoc phep: {exe_name or 'unknown'} (PID {peer_pid})", False


def get_peer_credentials(sock: socket.socket) -> Tuple[int, int, int]:
    """
    Lay thong tin danh tinh cua tien trinh client:
    - Tren Linux (AF_UNIX): dung SO_PEERCRED tra ve (pid, uid, gid).
    - Tren Linux (AF_INET TCP): tra ve (0, -1, -1) de tranh OSError va chan bypass.
    - Tren Windows (AF_INET TCP): tra PID thuc te qua GetExtendedTcpTable -> (peer_pid, 0, 0).
    """
    if sys.platform != "win32" and hasattr(socket, "SO_PEERCRED"):
        if sock.family == getattr(socket, "AF_UNIX", -1):
            import struct
            # struct ucred { pid_t pid; uid_t uid; gid_t gid; }; (3 ints: '3i')
            creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid, uid, gid = struct.unpack("3i", creds)
            return pid, uid, gid
        return 0, -1, -1
    if sys.platform == "win32":
        return _get_windows_tcp_peer_pid(sock), 0, 0
    return os.getpid(), 0, 0


def _query_windows_console_session_state() -> Tuple[str, int, int]:
    """
    Tra ve (username, session_state, session_flags) cua phien console Windows hien tai.
    - session_state == 0: WTSActive
    - session_flags == 1: WTS_SESSIONSTATE_UNLOCK (0 = WTS_SESSIONSTATE_LOCK)
    """
    if sys.platform != "win32":
        return "", -1, -1
    try:
        import ctypes
        import ctypes.wintypes as wt

        wts = ctypes.windll.wtsapi32
        k32 = ctypes.windll.kernel32
        sid = k32.WTSGetActiveConsoleSessionId()
        if sid == 0xFFFFFFFF:
            return "", -1, -1

        buf = ctypes.c_void_p()
        bytes_ret = wt.DWORD()
        username = ""
        if wts.WTSQuerySessionInformationW(None, sid, 5, ctypes.byref(buf), ctypes.byref(bytes_ret)) and buf.value:
            username = ctypes.wstring_at(buf.value) or ""
            wts.WTSFreeMemory(buf)
        elif buf.value:
            wts.WTSFreeMemory(buf)

        class _WTSINFOEX_LEVEL1_W(ctypes.Structure):
            _fields_ = [
                ("SessionId", wt.DWORD),
                ("SessionState", ctypes.c_int),
                ("SessionFlags", wt.LONG),
            ]

        buf2 = ctypes.c_void_p()
        state = -1
        flags = -1
        if wts.WTSQuerySessionInformationW(None, sid, 25, ctypes.byref(buf2), ctypes.byref(bytes_ret)) and buf2.value:
            level = ctypes.c_int.from_address(buf2.value).value
            if level == 1:
                off = ctypes.sizeof(ctypes.c_void_p)
                info = _WTSINFOEX_LEVEL1_W.from_address(buf2.value + off)
                state = int(info.SessionState)
                flags = int(info.SessionFlags)
            wts.WTSFreeMemory(buf2)
        elif buf2.value:
            wts.WTSFreeMemory(buf2)

        return username, state, flags
    except Exception:
        return "", -1, -1


class FaceIDDaemon:
    """
    FaceID Daemon Bao Mat Chay Ngam (Dual-Platform: Ubuntu 24.04 LTS / Windows Dev):
    1. Khoi dong thong minh: In banner thong tin he dieu hanh, socket/port dang hoat dong.
    2. Tamper Protection: Kiem tra checksum SHA-256 cua ca 3 models ONNX khi khoi dong.
    3. SO_PEERCRED: Kiem tra danh tinh process client goi den (chi root hoac cung user).
    4. Anti-Path-Traversal: Validate username regex theo chuan POSIX / Windows.
    5. Contextual Policy: Doc chinh sach rieng theo tung service PAM / Windows tu config/policy.json.
    6. Information Hiding: Client chi nhan FAILED, khong lo chi tiet bao mat ra ngoai.
    7. Hot-Reload & Dynamic Control: Ho tro bat/tat (on/off) va dung daemon (stop) qua IPC tuc thi.
    """

    def __init__(
        self,
        config_path: Optional[str] = None,
        socket_path: Optional[str] = None,
        max_failures: Optional[int] = None,
        lockout_duration_sec: Optional[float] = None,
        verify_timeout_sec: Optional[float] = None,
        defer_model_load: bool = False,
    ):
        self.os_type = "Windows (Dev Mode)" if sys.platform == "win32" else "Linux/Ubuntu 24.04 (Production Mode)"
        
        # Doc config tong
        self.cfg_file = config_path or get_fhs_path("config.json", category="config")
        self.config = {}
        if os.path.exists(self.cfg_file):
            try:
                cfg_ok, cfg_reason = verify_config_file(self.cfg_file)
                if not cfg_ok:
                    logger.error(f"[SECURITY] Tu choi nap {self.cfg_file}: {cfg_reason}")
                else:
                    with open(self.cfg_file, "r", encoding="utf-8") as f:
                        self.config = json.load(f)
            except Exception:
                self.config = {}

        sys_cfg = self.config.get("system", {})
        sec_cfg = self.config.get("security", {})
        cam_cfg = self.config.get("camera", {})

        self.enabled = True
        self.allow_masked_face = DEFAULT_ALLOW_MASKED_FACE
        self.mode = sys_cfg.get("mode", "standalone_test")
        self.debug = sys_cfg.get("debug", True)
        self.socket_path = socket_path or sys_cfg.get("socket_path", DEFAULT_SOCKET_PATH)
        self.windows_port = sys_cfg.get("windows_port", 8888)
        self.verify_timeout_sec = verify_timeout_sec if verify_timeout_sec is not None else DEFAULT_VERIFY_TIMEOUT_SEC
        self.pid_file = get_fhs_path(os.path.join("daemon", "daemon.pid"), category="data")

        # Doc toan bo chinh sach dong (enabled, allow_masked_face, contextual_policies, rate_limit) tu policy.json
        self.policy = {}
        rl_pol = {}
        try:
            policy_file = get_fhs_path("policy.json", category="config")
            if os.path.exists(policy_file):
                pol_ok, pol_reason = verify_config_file(policy_file)
                if not pol_ok:
                    logger.error(f"[SECURITY] Tu choi nap {policy_file}: {pol_reason}")
                else:
                    with open(policy_file, "r", encoding="utf-8") as pf:
                        full_pol = json.load(pf)
                    pol_sys = full_pol.get("system", {})
                    self.enabled = bool(pol_sys.get("enabled", True))
                    self.allow_masked_face = bool(pol_sys.get("allow_masked_face", DEFAULT_ALLOW_MASKED_FACE))
                    self.policy = full_pol.get("contextual_policies", {})
                    rl_pol = full_pol.get("rate_limit", {})
        except Exception as e:
            logger.warning(f"[-] Khong the doc policy.json luc khoi dong: {e}")

        # In Banner Khoi Dong
        self._print_startup_banner()

        # Khoi tao Rate Limiter (rate_limit tu policy.json; flood limit tu config.json)
        effective_max_failures = max_failures if max_failures is not None else int(rl_pol.get("max_consecutive_failures", DEFAULT_MAX_FAILURES))
        effective_lockout = lockout_duration_sec if lockout_duration_sec is not None else float(rl_pol.get("lockout_duration_sec", DEFAULT_LOCKOUT_SEC))
        flood_limit = int(sec_cfg.get("flood_max_requests_per_sec", sec_cfg.get("rate_limiting", {}).get("flood_max_requests_per_sec", 5)))

        self.rate_limiter = RateLimiter(
            max_failures=effective_max_failures,
            lockout_duration_sec=effective_lockout,
            max_requests_per_window=flood_limit
        )

        # Khoi tao Camera Manager
        self.camera_mgr = LinuxCameraManager(
            device_index=cam_cfg.get("device_index", 0),
            width=cam_cfg.get("width", 640),
            height=cam_cfg.get("height", 480),
            open_timeout_sec=cam_cfg.get("open_timeout_sec", 1.0)
        )

        self.running = False
        self._auth_lock = threading.Lock()
        self._server_sock: Optional[socket.socket] = None
        self._sec_cfg = sec_cfg
        self._defer_model_load = bool(defer_model_load)
        self._models_ready = threading.Event()
        self._models_load_error: Optional[str] = None

        self.detector = None
        self.fiqa = None
        self.anti_spoof = None
        self.embedder = None
        self.fusion = None

        # Bo nho dem (RAM Cache) cho config, policy va templates .npy de tranh doc dia lap lai (dac biet luc vua boot)
        self._cache_lock = threading.Lock()
        self._cfg_mtime_ns: int = -1
        self._pol_mtime_ns: int = -1
        self._tpl_sig = None
        self._tpl_cache: list = []
        self._masked_tpl_sig = None
        self._masked_tpl_cache: list = []
        self._has_unlocked_since_boot: bool = False

        if sys.platform == "win32":
            self._refresh_windows_session_unlock_state()
            threading.Thread(
                target=self._windows_session_monitor_loop,
                name="WinSessionMonitor",
                daemon=True,
            ).start()

        if sys.platform != "win32":
            try:
                from platforms.linux.gdm_hook import sync_gdm_localization
                sync_gdm_localization(self.enabled)
            except Exception:
                pass

        # Neu khong defer (VD: unit test goi truc tiep), nap model ngay trong __init__;
        # Neu defer_model_load=True (daemon.py), start() se mo cong Socket NGAY LAP TUC (< 50ms) roi nap model song song o nen!
        if not self._defer_model_load:
            self._init_ai_and_warmup()

    def _refresh_windows_session_unlock_state(self):
        """Cap nhat trang thai da mo khoa desktop it nhat 1 lan ke tu luc khoi dong/dang xuat."""
        if sys.platform != "win32":
            return
        username, state, flags = _query_windows_console_session_state()
        if username and state == 0 and flags == 1:
            self._has_unlocked_since_boot = True
        elif username == "" and state != -1:
            self._has_unlocked_since_boot = False

    def _windows_session_monitor_loop(self):
        """Theo doi nhe nhang trang thai session Windows de phan biet Boot/ARSO voi Win+L."""
        while True:
            self._refresh_windows_session_unlock_state()
            time.sleep(1.5)

    def _init_ai_and_warmup(self):
        """Kiem tra SHA-256, nap song song cac Model AI vao RAM va chay pre-warm."""
        try:
            if self._sec_cfg.get("verify_model_sha256", True):
                self._verify_models_integrity(self._sec_cfg.get("model_hashes", {}))

            logger.info("[*] Dang nap san cac Model AI vao bo nho RAM...")
            t0 = time.time()
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=4) as pool:
                f_det = pool.submit(YuNetDetector)
                f_pad = pool.submit(MiniFASNetDetector, real_threshold=PAD_REAL_THRESHOLD)
                f_emb = pool.submit(ArcFaceEmbedder)
                f_fus = pool.submit(
                    MultiModalFusionEngine,
                    sim_threshold=DEFAULT_SIM_THRESHOLD,
                    decision_threshold=DEFAULT_DECISION_THRESHOLD,
                )
                self.fiqa = FaceQualityAssessor()
                self.detector = f_det.result()
                self.anti_spoof = f_pad.result()
                self.embedder = f_emb.result()
                self.fusion = f_fus.result()
            logger.info(f"[+] Da nap thanh cong toan bo AI Models vao RAM trong {(time.time() - t0):.2f}s!")
            self._models_ready.set()
            self._background_warmup()
        except Exception as e:
            self._models_load_error = str(e)
            self._models_ready.set()
            logger.error(f"[FATAL] Loi khi nap Model AI: {e}")
            if not self._defer_model_load:
                raise

    def _background_warmup(self):
        """Chay nhap 1 khung hinh gia qua ONNX (YuNet, MiniFASNet, ArcFace) & MediaPipe ngay khi Daemon khoi dong."""
        t0 = time.time()
        try:
            dummy = np.zeros((480, 640, 3), dtype=np.uint8)
            dummy_box = (120, 420, 360, 220)
            dummy_lms = np.array(
                [[280.0, 200.0], [360.0, 200.0], [320.0, 240.0], [290.0, 290.0], [350.0, 290.0]],
                dtype=np.float32,
            )

            # 1. Warm-up ONNX Runtime graphs (YuNet, MiniFASNet, ArcFace)
            self.detector.detect(dummy)
            self.anti_spoof.predict_smoothed(dummy, dummy_box)
            self.anti_spoof.reset()
            self.embedder.extract(dummy, dummy_box, landmarks=dummy_lms)
            if self.allow_masked_face:
                self.embedder.extract_masked(dummy, dummy_box, landmarks=dummy_lms)

            warmed = ["ONNX(YuNet+PAD+ArcFace)"]

            # 2. Pre-warm MediaPipe FaceMesh neu dang bat che do deo khau trang
            if self.allow_masked_face and warmup_face_mesh():
                warmed.append("FaceMesh")

            # 3. Pre-warm MediaPipe Hands neu co bat ky chinh sach nao bat Active Liveness
            any_liveness = any(
                bool(p.get("require_active_liveness", False))
                for p in (self.policy or {}).values()
                if isinstance(p, dict)
            )
            if any_liveness and warmup_mp_hands():
                warmed.append("MPHands")

            # 4. Nap san toan bo templates (.npy) vao RAM cache ngay luc khoi dong
            self._get_cached_templates(include_masked=self.allow_masked_face, force=True)
            warmed.append("TemplatesRAM")

            logger.info(f"[+] Pre-warm AI nen hoan tat trong {(time.time() - t0):.2f}s ({', '.join(warmed)})")
        except Exception as e:
            logger.debug(f"Pre-warm AI nen bo qua loi nho: {e}")

    @staticmethod
    def _dir_npy_signature(dir_path: str) -> tuple:
        """Tao chu ky metadata (ten, mtime_ns, size) cua cac file .npy de kiem tra thay doi ma khong can doc noi dung."""
        if not os.path.exists(dir_path):
            return ()
        items = []
        try:
            with os.scandir(dir_path) as it:
                for entry in it:
                    if entry.is_file() and entry.name.endswith(".npy"):
                        st = entry.stat()
                        items.append((entry.name, st.st_mtime_ns, st.st_size))
        except Exception:
            return ()
        items.sort()
        return tuple(items)

    def _get_cached_templates(self, include_masked: bool = False, force: bool = False) -> tuple[list, list]:
        """Lay danh sach template tu RAM cache; chi doc lai tu o cung khi co file .npy thay doi hoac force=True."""
        emb_dir = get_fhs_path("embeddings", category="data")
        masked_dir = os.path.join(emb_dir, "masked")
        with self._cache_lock:
            cur_sig = self._dir_npy_signature(emb_dir)
            if force or cur_sig != self._tpl_sig:
                self._tpl_cache = load_all_enrolled_templates(emb_dir=emb_dir)
                self._tpl_sig = cur_sig

            if include_masked:
                cur_m_sig = self._dir_npy_signature(masked_dir)
                if force or cur_m_sig != self._masked_tpl_sig:
                    self._masked_tpl_cache = load_all_enrolled_masked_templates(emb_dir=emb_dir)
                    self._masked_tpl_sig = cur_m_sig
                masked_out = list(self._masked_tpl_cache)
            else:
                masked_out = []
            return list(self._tpl_cache), masked_out

    def _reload_config(self, force: bool = False):
        """Doc lai config.json va policy.json chi khi file thay doi mtime hoac force=True (Hot-Reload + RAM Cache)."""
        if os.path.exists(self.cfg_file):
            try:
                cfg_mtime = os.stat(self.cfg_file).st_mtime_ns
                if force or cfg_mtime != self._cfg_mtime_ns:
                    cfg_ok, cfg_reason = verify_config_file(self.cfg_file)
                    if not cfg_ok:
                        logger.error(f"[SECURITY] Tu choi hot-reload {self.cfg_file}: {cfg_reason}")
                    else:
                        with open(self.cfg_file, "r", encoding="utf-8") as f:
                            self.config = json.load(f)
                        self._cfg_mtime_ns = cfg_mtime
                        sys_cfg = self.config.get("system", {})
                        self.mode = sys_cfg.get("mode", "standalone_test")

                        # Hot-reload camera device_index
                        cam_cfg = self.config.get("camera", {})
                        new_dev_idx = cam_cfg.get("device_index", 0)
                        if hasattr(self.camera_mgr, "device_index") and self.camera_mgr.device_index != new_dev_idx:
                            logger.info(f"[*] Hot-Reload: Cap nhat Camera Device Index: {self.camera_mgr.device_index} -> {new_dev_idx}")
                            self.camera_mgr.device_index = new_dev_idx
            except Exception as e:
                logger.warning(f"[-] Khong the doc file config {self.cfg_file}: {e}")

        policy_file = get_fhs_path("policy.json", category="config")
        if os.path.exists(policy_file):
            try:
                pol_mtime = os.stat(policy_file).st_mtime_ns
                if force or pol_mtime != self._pol_mtime_ns:
                    pol_ok, pol_reason = verify_config_file(policy_file)
                    if not pol_ok:
                        logger.error(f"[SECURITY] Tu choi hot-reload {policy_file}: {pol_reason}")
                    else:
                        with open(policy_file, "r", encoding="utf-8") as pf:
                            full_pol = json.load(pf)
                        self._pol_mtime_ns = pol_mtime
                        self.policy = full_pol.get("contextual_policies", {})
                        pol_sys = full_pol.get("system", {})
                        self.enabled = bool(pol_sys.get("enabled", True))
                        prev_masked = self.allow_masked_face
                        self.allow_masked_face = bool(
                            pol_sys.get("allow_masked_face", DEFAULT_ALLOW_MASKED_FACE)
                        )
                        if self.allow_masked_face and not prev_masked:
                            threading.Thread(target=warmup_face_mesh, daemon=True).start()
                        rl_data = full_pol.get("rate_limit", {})
                        new_max_fail = int(rl_data.get("max_consecutive_failures", DEFAULT_MAX_FAILURES))
                        new_lockout = float(rl_data.get("lockout_duration_sec", DEFAULT_LOCKOUT_SEC))
                        if hasattr(self, "rate_limiter"):
                            if self.rate_limiter.max_failures != new_max_fail:
                                self.rate_limiter.max_failures = new_max_fail
                                logger.info(f"[*] Hot-Reload: Cap nhat Max Failures -> {new_max_fail}")
                            if self.rate_limiter.lockout_duration_sec != new_lockout:
                                self.rate_limiter.lockout_duration_sec = new_lockout
                                logger.info(f"[*] Hot-Reload: Cap nhat Lockout Duration -> {new_lockout}s")
            except Exception:
                pass

    def _save_enabled_state(self, enabled_state: bool):
        """Luu trang thai enabled duy nhat vao policy.json va cap nhat ngay trong RAM."""
        self.enabled = enabled_state
        if sys.platform != "win32":
            try:
                from platforms.linux.gdm_hook import sync_gdm_localization
                sync_gdm_localization(enabled_state)
            except Exception:
                pass
        policy_file = get_fhs_path("policy.json", category="config")
        if os.path.exists(policy_file):
            try:
                with open(policy_file, "r", encoding="utf-8") as pf:
                    pol = json.load(pf)
                pol.setdefault("system", {})["enabled"] = enabled_state
                with open(policy_file, "w", encoding="utf-8") as pf:
                    json.dump(pol, pf, indent=2)
                sign_config_file(policy_file)
                self._pol_mtime_ns = os.stat(policy_file).st_mtime_ns
            except Exception as e:
                logger.warning(f"[-] Khong the luu trang thai enabled vao {policy_file}: {e}")

    def _load_policy(self) -> dict:
        """Nap file policy theo ngu canh dich vu (sudo, screensaver, gdm, windows-unlock...)."""
        policy_file = get_fhs_path("policy.json", category="config")
        if os.path.exists(policy_file):
            try:
                with open(policy_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data.get("contextual_policies", {})
            except Exception as e:
                logger.warning(f"[-] Khong the doc policy tu {policy_file}: {e}")
        return {}

    def _print_startup_banner(self):
        """In log khoi dong chi tiet de nguoi dung biet he thong dang hoat dong o moi truong nao."""
        listen_target = f"Port TCP {self.windows_port} (Local Loopback)" if sys.platform == "win32" else f"Unix Socket '{self.socket_path}'"
        banner = f"""
================================================================================
  FACEID HYBRID DAEMON - PHIEN BAN 2.1.0 (SECURE EDITION)
  He dieu hanh phat hien: {self.os_type}
  Trang thai hoat dong   : {'[BAT / ENABLED]' if self.enabled else '[TAT / DISABLED (Bypass)]'}
  Che do van hanh        : {self.mode.upper()}
  Diem lang nghe IPC     : {listen_target}
================================================================================
"""
        print(banner)
        logger.info(f"[*] Khoi dong FaceID Daemon tren {self.os_type} (Mode: {self.mode})")

    def _verify_models_integrity(self, expected_hashes: dict):
        """Xac minh tinh toan ven cryptographic hash SHA-256 cua toan bo model ONNX."""
        models_map = {
            "detector": "face_detection_yunet.onnx",
            "anti_spoof": "minifasnet_v2.onnx",
            "embedder": "arcface.onnx"
        }
        for name, rel_filename in models_map.items():
            full_path = get_fhs_path(rel_filename, category="models")
            expected = expected_hashes.get(name)
            if expected:
                if verify_file_sha256(full_path, expected):
                    logger.info(f"[+] SHA-256 Integrity Verified OK: {name} ({os.path.basename(full_path)})")
                else:
                    logger.error(f"[FATAL] Model {name} bi sai lech SHA-256 checksum! Co the file da bi sua doi.")
                    raise RuntimeError(f"Tamper Detection: Model {name} hash mismatch!")

    def authenticate_user(self, user: str, service: str = "sudo", peer_pid: int = 0, peer_uid: int = 0, client_conn: Optional[socket.socket] = None) -> dict:
        """Thuc hien xac thuc 1:1 voi Policy theo tung dich vu PAM / Windows Credential Provider."""
        # 0. Hot-reload trang thai enabled va policy tu RAM cache (chi doc dia neu file thay doi)
        self._reload_config()

        # 1. Kiem tra cong tac tong
        if not self.enabled:
            logger.info(f"[*] FaceID dang o trang thai DISABLED -> Chuyen thang sang Password.")
            return {"status": "BYPASS", "fallback": "PASSWORD"}

        # 2. Validate Username Regex chong Path Traversal
        if not validate_username(user):
            logger.warning(f"[AUDIT] Phat hien username KHONG HOP LE tu PID {peer_pid}: '{user}'! Tu choi ngay.")
            return {"status": "FAILED", "fallback": "PASSWORD"}

        # 3. Kiem tra Lockout state
        lock_status = self.rate_limiter.get_lockout_status(user)
        if lock_status.is_locked:
            logger.warning(f"[AUDIT] Tu choi do Lockout: User '{user}' con {lock_status.remaining_seconds}s (PID: {peer_pid}).")
            return {"status": "LOCKED_OUT", "remaining_seconds": lock_status.remaining_seconds, "fallback": "PASSWORD"}

        # 4. Lay Contextual Policy cho service nay
        if sys.platform == "win32" and service == "windows-unlock":
            self._refresh_windows_session_unlock_state()
            if not self._has_unlocked_since_boot:
                logger.info(
                    "[*] Phat hien phien dang nhap dau tien sau khi khoi dong/dang xuat (ARSO) -> Ap dung chinh sach 'windows-logon'."
                )
                service = "windows-logon"

        svc_policy = self.policy.get(service, self.policy.get("default", {}))
        decision_thresh = svc_policy.get("decision_threshold", DEFAULT_DECISION_THRESHOLD)
        sim_thresh = svc_policy.get("sim_threshold", DEFAULT_SIM_THRESHOLD)
        require_active = svc_policy.get("require_active_liveness", True)
        timeout_sec = svc_policy.get("active_timeout_sec", self.verify_timeout_sec)

        # Dam bao Model AI da nap xong neu request AUTH den ngay giay dau tien sau khi bat may (Fast-Listen)
        if not self._models_ready.is_set():
            self._models_ready.wait(timeout=15.0)
        if self._models_load_error or self.detector is None or self.embedder is None:
            logger.error(f"[AUDIT] AI Models chua san sang ({self._models_load_error}) -> Fallback Password.")
            return {"status": "FAILED", "fallback": "PASSWORD"}

        logger.info(f"[AUDIT] Yeu cau xac thuc user='{user}' (Service='{service}', PID={peer_pid}, Thresh={decision_thresh})")

        # 5. Kiem tra template tu RAM cache: Ho tro che do 1:N thong minh (0ms doc dia)
        all_templates, all_masked = self._get_cached_templates(include_masked=self.allow_masked_face)
        if not all_templates:
            logger.warning(f"[AUDIT] He thong chua dang ky bat ky khuon mat nao.")
            return {"status": "NOT_ENROLLED", "fallback": "PASSWORD"}

        # Xac dinh danh sach mau so khop
        user_specific = [item for item in all_templates if item[0].lower() == user.lower()]
        if user_specific:
            # Uu tien nguoi dung hien tai truoc, tiep theo la cac khuon mat khac trong may
            match_candidates = user_specific + [item for item in all_templates if item[0].lower() != user.lower()]
        else:
            match_candidates = all_templates

        # Nap bo mau vung mat-tran (che do deo khau trang) tu RAM cache neu tinh nang duoc bat
        masked_candidates = []
        if self.allow_masked_face and all_masked:
            m_spec = [item for item in all_masked if item[0].lower() == user.lower()]
            masked_candidates = (
                m_spec + [item for item in all_masked if item[0].lower() != user.lower()]
                if m_spec else all_masked
            )

        logger.info(
            f"[*] San sang so khop 1:N voi {len(match_candidates)} khuon mat"
            f" (Che do khau trang: {'BAT' if self.allow_masked_face else 'TAT'}, {len(masked_candidates)} mau)."
        )

        def send_progress(msg: str):
            """Gui huong dan truc tiep ve terminal cua client."""
            if client_conn:
                try:
                    payload = json.dumps({"event": "progress", "message": msg}, ensure_ascii=False) + "\n"
                    client_conn.sendall(payload.encode("utf-8"))
                except Exception:
                    pass

        # 6. Mo camera an toan voi Non-blocking Lock chong tranh chap giua cac thread
        if not self._auth_lock.acquire(blocking=False):
            logger.warning(f"[AUDIT] CAMERA_BUSY: Dang co phien xac thuc khac chay (PID {peer_pid}).")
            send_progress("Camera đang bận. Vui lòng sử dụng mật mã dự phòng")
            return {
                "status": "CAMERA_BUSY",
                "fallback": "PASSWORD",
                "message": "Camera đang bận. Vui lòng sử dụng mật mã dự phòng",
                "error": "CAMERA_BUSY"
            }

        try:
            self.anti_spoof.reset()
            with self.camera_mgr.acquire() as cap:
                logger.info(f"[*] Camera BAT thanh cong. Tien hanh quet khuon mat...")
                is_gdm_svc = service in ("gdm-password", "gnome-screensaver")
                if not is_gdm_svc:
                    send_progress("Camera đã bật — Đang tìm kiếm khuôn mặt, vui lòng nhìn thẳng...")
                challenge = ChallengeResponseDetector(timeout_sec=timeout_sec, preload_hands=False)
                if require_active:
                    chosen_action = challenge.reset_challenge()
                    send_progress(f"Yêu cầu cử động: {chosen_action.value}")
                t_start = time.time()

                best_decision = None
                active_passed = not require_active
                last_hint_sent = ""
                last_phase_sent = ""
                no_face_since = time.time()
                off_angle_since = 0.0
                frontal_streak = 0
                mask_smoother = MaskStateSmoother(enter_threshold=MASK_DETECT_THRESHOLD, exit_threshold=max(0.32, MASK_DETECT_THRESHOLD - 0.18))

                while time.time() - t_start < timeout_sec:
                    ret, frame = cap.read()
                    if not ret or frame is None or frame.size == 0:
                        time.sleep(0.02)
                        continue

                    # Pipeline AI
                    detections = self.detector.detect(frame)
                    if len(detections) == 0:
                        frontal_streak = 0
                        off_angle_since = 0.0
                        if is_gdm_svc and not last_phase_sent and (time.time() - t_start >= 0.7):
                            send_progress("Camera đang quét — Vui lòng nhìn thẳng...")
                            last_phase_sent = "NO_FACE"
                        elif time.time() - no_face_since >= 1.5 and last_phase_sent != "NO_FACE":
                            send_progress("Chưa thấy khuôn mặt — Vui lòng đưa mặt vào trước camera...")
                            last_phase_sent = "NO_FACE"
                        continue
                    no_face_since = time.time()

                    # Chon chu the chinh (Primary Subject): Sap xep theo dien tich Bounding Box giam dan de chon mat lon nhat (gan camera nhat)
                    # box dinh dang: (top, right, bottom, left) -> Dien tich = (bottom - top) * (right - left)
                    detections.sort(key=lambda d: (d[0][2] - d[0][0]) * (d[0][1] - d[0][3]), reverse=True)
                    box, landmarks, det_conf = detections[0]

                    # Kiem tra kich thuoc mat chu the chinh (tranh mat o qua xa / tap am)
                    face_h = box[2] - box[0]
                    face_w = box[1] - box[3]
                    if face_h < MIN_FACE_SIZE_PX or face_w < MIN_FACE_SIZE_PX:
                        frontal_streak = 0
                        continue
                    quality = self.fiqa.evaluate_quality(frame, box, landmarks)
                    pose = (quality.yaw, quality.pitch, quality.roll)

                    # Phat hien deo khau trang (co lam muot EMA + Hysteresis tranh nhap nhay 5 cham <-> 2 cham)
                    is_masked = False
                    if self.allow_masked_face:
                        _, raw_m_conf = detect_face_mask(frame, box, landmarks, threshold=MASK_DETECT_THRESHOLD)
                        is_masked, _ = mask_smoother.update(raw_m_conf)
                        if is_masked:
                            landmarks = refine_eye_landmarks(frame, box, landmarks)
                        if (
                            require_active
                            and not active_passed
                            and is_masked
                            and challenge.current_action not in MASK_SAFE_ACTIONS
                        ):
                            chosen_action = challenge.reset_challenge(masked_mode=True)
                            hint_msg = f"Phát hiện đeo khẩu trang — {chosen_action.value}"
                            logger.info(f"[*] Chuyen thu thach Liveness tuong thich khau trang: {chosen_action.name}")
                            send_progress(hint_msg)
                            last_hint_sent = hint_msg

                    if not active_passed:
                        p, hint, _ = challenge.check_action(frame, pose, landmarks, box)
                        if hint and hint != last_hint_sent:
                            logger.info(f"[*] Thu thach liveness: {hint}")
                            send_progress(f"{hint}")
                            last_hint_sent = hint
                        if p:
                            active_passed = True
                            frontal_streak = 0
                            # Gia han them toi thieu 5.0s de nguoi dung thong tha quay mat ve chinh dien
                            t_start = max(t_start, time.time() - timeout_sec + POST_LIVENESS_WINDOW_SEC)
                            logger.info("[+] Thu thach liveness: HOAN THANH! Cho khuon mat ve chinh dien...")
                            send_progress("Xác thực cử động thành công! Vui lòng nhìn thẳng...")
                            continue

                    if active_passed:
                        pose_returned = True
                        if require_active and challenge._pose_base is not None and chosen_action in (
                            ActionType.LOOK_UP, ActionType.NOD_DOWN, ActionType.TURN_LEFT, ActionType.TURN_RIGHT
                        ):
                            byaw, bpitch = challenge._pose_base
                            cur_y, cur_p = getattr(challenge, "_pose_ema", None) or (quality.yaw, quality.pitch)
                            cur_y = 0.60 * quality.yaw + 0.40 * cur_y
                            cur_p = 0.60 * quality.pitch + 0.40 * cur_p
                            challenge._pose_ema = (cur_y, cur_p)
                            if abs(cur_y - byaw) > POSE_RETURN_MAX_DYAW or abs(cur_p - bpitch) > POSE_RETURN_MAX_DPITCH:
                                pose_returned = False

                        is_strict_frontal = quality.passed and abs(quality.yaw) <= STRICT_FRONTAL_MAX_YAW and abs(quality.pitch) <= STRICT_FRONTAL_MAX_PITCH and pose_returned
                        if not is_strict_frontal:
                            frontal_streak = 0
                            if off_angle_since == 0.0:
                                off_angle_since = time.time()
                            elif time.time() - off_angle_since >= 0.8 and last_phase_sent != "LOOK_STRAIGHT":
                                send_progress("Vui lòng nhìn thẳng vào camera và giữ yên...")
                                last_phase_sent = "LOOK_STRAIGHT"
                            continue
                        off_angle_since = 0.0
                        frontal_streak += 1
                        if require_active and frontal_streak < FRONTAL_STREAK_REQUIRED:
                            continue
                        scan_phase = "SCANNING_MASKED" if (self.allow_masked_face and is_masked and masked_candidates) else "SCANNING"
                        if last_phase_sent != scan_phase:
                            if not is_gdm_svc or last_phase_sent in ("NO_FACE", "LOOK_STRAIGHT"):
                                if scan_phase == "SCANNING_MASKED":
                                    send_progress("Đã thấy khuôn mặt (đeo khẩu trang) — Đang quét xác thực...")
                                else:
                                    send_progress("Đã thấy khuôn mặt — Đang quét xác thực danh tính...")
                            last_phase_sent = scan_phase
                        is_real, passive_score, _ = self.anti_spoof.predict_smoothed(frame, box)
                        use_masked_branch = bool(self.allow_masked_face and is_masked and masked_candidates)

                        if use_masked_branch:
                            emb = self.embedder.extract_masked(frame, box, landmarks=landmarks)
                            active_candidates = masked_candidates
                            cur_sim_thresh = max(MASKED_MIN_SIM_THRESHOLD, sim_thresh - MASKED_SIM_OFFSET)
                            cur_dec_thresh = max(MASKED_MIN_DECISION_THRESHOLD, decision_thresh - MASKED_DECISION_OFFSET)
                            adj_passive = min(1.0, passive_score + MASKED_PAD_BOOST) if passive_score >= 0.35 else passive_score
                        else:
                            emb = self.embedder.extract(frame, box, landmarks=landmarks)
                            active_candidates = match_candidates
                            cur_sim_thresh = sim_thresh
                            cur_dec_thresh = decision_thresh
                            adj_passive = passive_score

                        effective_passive = adj_passive if quality.is_live_fft else (adj_passive * MOIRE_PASSIVE_PENALTY)
                        fiqa_weight = (1.0 if quality.passed else LOW_FIQA_PENALTY) * (1.0 if quality.is_live_fft else MOIRE_FIQA_PENALTY)

                        # Duyet qua tat ca cac ung vien khuon mat hop le trong may (1:N Smart Matching)
                        for cand_name, cand_templates in active_candidates:
                            sim_pairs = []
                            for t in cand_templates:
                                d = self.embedder.compute_distance(emb, t)
                                sim_pairs.append((float(1.0 - d), t))
                            sim_pairs.sort(key=lambda x: x[0], reverse=True)
                            best_sim, best_t = sim_pairs[0]

                            if len(sim_pairs) >= 2:
                                effective_sim = TOP1_TEMPLATE_WEIGHT * best_sim + TOP2_TEMPLATE_WEIGHT * sim_pairs[1][0]
                            else:
                                effective_sim = best_sim

                            decision = self.fusion.evaluate_fused(
                                passive_score=effective_passive,
                                active_passed=True,
                                probe_emb=emb,
                                template_emb=best_t,
                                raw_cosine_sim=effective_sim,
                                best_user=cand_name,
                                fiqa_score=fiqa_weight,
                                sim_threshold=cur_sim_thresh,
                                decision_threshold=cur_dec_thresh,
                            )

                            if decision.success and decision.confidence_score >= cur_dec_thresh:
                                best_decision = decision
                                mode_tag = " [MASKED]" if use_masked_branch else ""
                                logger.info(f"[+] Khop thanh cong voi khuon mat: '{cand_name}'{mode_tag} (conf={decision.confidence_score:.3f})")
                                break

                        if best_decision and best_decision.success:
                            break

                # Ket qua xac thuc
                final_dec_thresh = (
                    max(MASKED_MIN_DECISION_THRESHOLD, decision_thresh - MASKED_DECISION_OFFSET)
                    if (self.allow_masked_face and masked_candidates)
                    else decision_thresh
                )
                if best_decision and best_decision.success and best_decision.confidence_score >= final_dec_thresh:
                    self.rate_limiter.record_success(user)
                    cand_display = cand_name if 'cand_name' in locals() and cand_name else user
                    matched_masked = bool(locals().get("use_masked_branch", False))
                    if matched_masked:
                        send_progress(f"Xác thực thành công ({cand_display}) đang đeo khẩu trang! Đang mở khóa...")
                    else:
                        send_progress(f"Xác thực thành công ({cand_display})! Đang mở khóa...")
                    time.sleep(0.1) # Cho 100ms de man hinh LogonUI kip hien thi thong bao truoc khi mo khoa
                    if sys.platform == "win32" and service in ("windows-logon", "windows-unlock"):
                        self._has_unlocked_since_boot = True
                    logger.info(f"[AUDIT] AUTH_SUCCESS user='{user}' svc='{service}' conf={best_decision.confidence_score:.3f} masked={matched_masked}")
                    return {
                        "status": "SUCCESS",
                        "user": user,
                        "confidence": float(best_decision.confidence_score),
                        "matched_user": cand_display,
                        "masked": matched_masked
                    }
                else:
                    new_status = self.rate_limiter.record_failure(user)
                    rem_tries = max(0, self.rate_limiter.max_failures - new_status.consecutive_failures)
                    logger.warning(f"[AUDIT] AUTH_FAILED user='{user}' svc='{service}' (Con lai {rem_tries} lan)")
                    # Client chi nhan FAILED, khong ro ri chi tiet ky thuat ra ben ngoai
                    return {
                        "status": "FAILED",
                        "fallback": "PASSWORD"
                    }

        except CameraBusyError as e:
            logger.warning(f"[AUDIT] CAMERA_BUSY tu PID {peer_pid}: {e}. Fallback password ngay.")
            send_progress("Camera đang bận hoặc không thể mở. Vui lòng sử dụng mật mã dự phòng")
            return {
                "status": "CAMERA_BUSY",
                "fallback": "PASSWORD",
                "message": "Camera đang bận hoặc không thể mở. Vui lòng sử dụng mật mã dự phòng",
                "error": "CAMERA_BUSY"
            }
        except VirtualCameraDetectedError as e:
            logger.error(f"[AUDIT] VIRTUAL_CAMERA_BLOCKED tu PID {peer_pid}: {e}")
            send_progress("Camera không hợp lệ. Vui lòng sử dụng mật mã dự phòng")
            return {
                "status": "CAMERA_BUSY",
                "fallback": "PASSWORD",
                "message": "Camera không hợp lệ. Vui lòng sử dụng mật mã dự phòng",
                "error": "VIRTUAL_CAMERA_BLOCKED"
            }
        except CameraDeviceError as e:
            logger.warning(f"[AUDIT] CAMERA_DEVICE_ERROR tu PID {peer_pid}: {e}. Fallback password ngay.")
            send_progress("Không thể kết nối camera. Vui lòng sử dụng mật mã dự phòng")
            return {
                "status": "CAMERA_BUSY",
                "fallback": "PASSWORD",
                "message": "Không thể kết nối camera. Vui lòng sử dụng mật mã dự phòng",
                "error": "CAMERA_DEVICE_ERROR"
            }
        except Exception as e:
            logger.error(f"[AUDIT] System Error / Camera Error: {e}")
            send_progress("Không thể mở camera. Vui lòng sử dụng mật mã dự phòng")
            return {
                "status": "CAMERA_BUSY",
                "fallback": "PASSWORD",
                "message": "Không thể mở camera. Vui lòng sử dụng mật mã dự phòng",
                "error": str(e)
            }
        finally:
            self._auth_lock.release()

    def handle_client(self, conn: socket.socket):
        """Xu ly mot phien ket noi IPC tu PAM module kem kiem tra SO_PEERCRED."""
        peer_pid, peer_uid, peer_gid = 0, 0, 0
        should_stop_daemon = False
        try:
            conn.settimeout(10.0)
            
            # Kiem tra danh tinh process client:
            # - Linux: SO_PEERCRED (AF_UNIX)
            # - Windows: GetExtendedTcpTable + xac minh executable (LogonUI.exe hoac python cua du an)
            peer_pid, peer_uid, peer_gid = get_peer_credentials(conn)

            data = conn.recv(4096).decode("utf-8").strip()
            if not data:
                return

            win_is_logonui = False
            if sys.platform == "win32":
                win_ok, win_reason, win_is_logonui = _is_windows_peer_allowed(peer_pid)
                if not win_ok:
                    logger.warning(f"[SECURITY] Tu choi ket noi IPC tren Windows: {win_reason}! BI CHAN.")
                    conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                    return

            req = json.loads(data)
            action = req.get("action", "auth")
            user = req.get("user", "").strip()
            service = req.get("service", "sudo").strip()

            ADMIN_ACTIONS = ("enable", "disable", "reload", "stop")
            # DoS Flood Protection: chan ngay tai cua ngo truoc khi kiem tra quyen (tru lenh status read-only)
            if action != "status" and self.rate_limiter.check_flood_attack(
                f"pid:{peer_pid}" if sys.platform == "win32" else f"uid:{peer_uid}"
            ):
                conn.sendall(json.dumps({"status": "RATE_LIMITED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                return

            if sys.platform == "win32":
                if win_is_logonui:
                    if action not in ("auth", "status"):
                        logger.warning(f"[SECURITY] Tu choi lenh '{action}' tu LogonUI.exe (PID {peer_pid})! BI CHAN.")
                        conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                        return
                elif action in ADMIN_ACTIONS or action == "auth":
                    provided_tok = str(req.get("ipc_token", ""))
                    expected_tok = get_or_create_ipc_token()
                    if not provided_tok or not hmac.compare_digest(provided_tok, expected_tok):
                        logger.warning(f"[SECURITY] Tu choi lenh '{action}' tren Windows: thieu/sai IPC token (PID {peer_pid})! BI CHAN.")
                        conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                        return

            # Kiem tra SO_PEERCRED (Fail-Closed tren Linux):
            # 1. Cac lenh quan tri (enable, disable, reload, stop) chi cho phep root (UID 0), chinh UID chay Daemon,
            #    hoac chu so huu thu muc du an (de Dashboard GUI cua chu may tren Ubuntu van dieu khien duoc) qua AF_UNIX.
            # 2. Lenh AUTH chi cho phep root (PAM), chinh UID chay Daemon, hoac chinh user do qua AF_UNIX (chan bypass qua TCP peer_uid == -1).
            if sys.platform != "win32":
                allowed_admin_uids = {0, os.getuid()}
                try:
                    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    allowed_admin_uids.add(os.stat(project_root).st_uid)
                except OSError:
                    pass
                if action in ADMIN_ACTIONS and (peer_uid < 0 or peer_uid not in allowed_admin_uids):
                    logger.warning(f"[SECURITY] Tu choi lenh quan tri '{action}' tu PID {peer_pid} (UID {peer_uid})! BI CHAN.")
                    conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                    return
                if action == "auth" and peer_uid not in (0, os.getuid()):
                    if peer_uid < 0:
                        logger.warning(f"[SECURITY] Tu choi AUTH qua ket noi khong co SO_PEERCRED (UID {peer_uid}) cho user '{user}'! BI CHAN.")
                        conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                        return
                    import pwd
                    try:
                        caller_name = pwd.getpwuid(peer_uid).pw_name
                    except Exception as e:
                        logger.warning(f"[SECURITY] Khong xac minh duoc UID {peer_uid} (PID {peer_pid}): {e}! BI CHAN (Fail-Closed).")
                        conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                        return
                    if caller_name.lower() != user.lower():
                        logger.warning(f"[SECURITY] Process PID {peer_pid} (UID {peer_uid}:{caller_name}) co tinh goi AUTH cho user '{user}'! BI CHAN.")
                        conn.sendall(json.dumps({"status": "PERMISSION_DENIED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
                        return

            # Xu ly lenh status (read-only)
            if action == "status":
                self._reload_config()
                resp = {
                    "status": "OK",
                    "pid": os.getpid(),
                    "os": self.os_type,
                    "enabled": self.enabled,
                    "mode": self.mode,
                    "ready": self._models_ready.is_set(),
                }
            elif action == "enable":
                self._save_enabled_state(True)
                logger.info(f"[AUDIT] Cong tac FaceID da duoc BAT (ENABLED) qua IPC (PID: {peer_pid}).")
                resp = {"status": "OK", "enabled": True, "message": "FaceID ENABLED"}
            elif action == "disable":
                self._save_enabled_state(False)
                logger.info(f"[AUDIT] Cong tac FaceID da duoc TAT (DISABLED/BYPASS) qua IPC (PID: {peer_pid}).")
                resp = {"status": "OK", "enabled": False, "message": "FaceID DISABLED"}
            elif action == "reload":
                self._reload_config(force=True)
                self._get_cached_templates(include_masked=self.allow_masked_face, force=True)
                logger.info(f"[AUDIT] Da tai lai cau hinh config.json, policy.json & templates RAM (enabled={self.enabled}).")
                resp = {"status": "OK", "enabled": self.enabled}
            elif action == "stop":
                logger.info(f"[AUDIT] Nhan lenh DUNG DAEMON (STOP) qua IPC (PID: {peer_pid}).")
                resp = {"status": "STOPPING", "pid": os.getpid(), "message": "FaceID Daemon dang dung..."}
                should_stop_daemon = True
            elif action == "auth" and user:
                resp = self.authenticate_user(user, service=service, peer_pid=peer_pid, peer_uid=peer_uid, client_conn=conn)
            else:
                resp = {"status": "FAILED", "fallback": "PASSWORD"}

            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception as e:
            logger.error(f"Loi xu ly client IPC: {e}")
            try:
                conn.sendall(json.dumps({"status": "FAILED", "fallback": "PASSWORD"}).encode("utf-8") + b"\n")
            except Exception:
                pass
        finally:
            try:
                conn.shutdown(socket.SHUT_WR)
                conn.settimeout(0.05)
                drained = 0
                while drained < 262144:
                    chunk = conn.recv(16384)
                    if not chunk:
                        break
                    drained += len(chunk)
            except Exception:
                pass
            conn.close()
            if should_stop_daemon:
                threading.Thread(target=self.stop, daemon=True).start()

    def _accept_loop(self, sock: socket.socket):
        while self.running:
            try:
                conn, _ = sock.accept()
                client_thread = threading.Thread(target=self.handle_client, args=(conn,), daemon=True)
                client_thread.start()
            except Exception as e:
                if self.running:
                    logger.error(f"Loi chap nhan ket noi: {e}")

    def start(self):
        """Khoi chay Server Socket va luu PID."""
        # Luu PID file de faceidctl quan ly
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.pid_file)), exist_ok=True)
            with open(self.pid_file, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
            if sys.platform != "win32":
                try:
                    os.chmod(self.pid_file, 0o644)
                except OSError:
                    pass
        except Exception as e:
            logger.warning(f"[-] Khong the ghi PID file {self.pid_file}: {e}")

        self._tcp_sock: Optional[socket.socket] = None

        if hasattr(socket, "AF_UNIX") and sys.platform != "win32":
            sock_dir = os.path.dirname(os.path.abspath(self.socket_path))
            try:
                os.makedirs(sock_dir, exist_ok=True)
                if os.path.exists(self.socket_path):
                    os.remove(self.socket_path)
                self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self._server_sock.bind(self.socket_path)
                os.chmod(self.socket_path, 0o666)
            except (PermissionError, OSError):
                # Fallback sang /tmp/faceid.sock neu chay bang user thuong khong co quyen ghi /run/faceid
                self.socket_path = "/tmp/faceid.sock"
                if os.path.exists(self.socket_path):
                    try:
                        os.remove(self.socket_path)
                    except OSError:
                        pass
                self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self._server_sock.bind(self.socket_path)
                try:
                    os.chmod(self.socket_path, 0o666)
                except OSError:
                    pass
            self._server_sock.listen(16)
            logger.info(f"[+] Lang nghe Unix Socket tai: {self.socket_path}")

            # Chi mo cong TCP loopback phu 127.0.0.1:8888 tren Linux khi khong o che do production
            if self.mode != "production":
                try:
                    self._tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    self._tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    self._tcp_sock.bind(("127.0.0.1", self.windows_port))
                    self._tcp_sock.listen(16)
                    logger.info(f"[+] Lang nghe song song TCP Loopback tai: 127.0.0.1:{self.windows_port}")
                except Exception as e:
                    logger.warning(f"[-] Khong the mo cong TCP phu {self.windows_port}: {e}")
                    self._tcp_sock = None
        else:
            self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server_sock.bind(("127.0.0.1", self.windows_port))
            self._server_sock.listen(16)
            logger.info(f"[+] Lang nghe TCP Socket tai: 127.0.0.1:{self.windows_port} (Windows Dev Mode)")

        self.running = True
        # Thong bao systemd READY=1 ngay khi Socket da san sang lang nghe (neu chay voi Type=notify)
        if sys.platform != "win32" and os.environ.get("NOTIFY_SOCKET"):
            try:
                notify_addr = os.environ["NOTIFY_SOCKET"]
                if notify_addr.startswith("@"):
                    notify_addr = "\0" + notify_addr[1:]
                ns = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                try:
                    ns.connect(notify_addr)
                    ns.sendall(b"READY=1")
                finally:
                    ns.close()
            except Exception:
                pass

        # Neu bat Fast-Listen (defer_model_load=True), nap song song cac Model AI ngay sau khi mo cong Socket!
        if self._defer_model_load and not self._models_ready.is_set():
            threading.Thread(target=self._init_ai_and_warmup, daemon=True).start()

        if self._tcp_sock is not None:
            threading.Thread(target=self._accept_loop, args=(self._tcp_sock,), daemon=True).start()

        self._accept_loop(self._server_sock)

    def stop(self):
        """Dung daemon va don dep socket / PID file."""
        self.running = False
        for s in (self._server_sock, getattr(self, "_tcp_sock", None)):
            if s:
                try:
                    s.close()
                except Exception:
                    pass
        if os.path.exists(self.socket_path) and sys.platform != "win32":
            try:
                os.remove(self.socket_path)
            except OSError:
                pass
        if os.path.exists(self.pid_file):
            try:
                os.remove(self.pid_file)
            except OSError:
                pass
        logger.info("[*] FaceID Daemon da dung an toan.")

"""
Windows LSA Secret helper for FaceID Hybrid Credential Provider.

Stores the Windows unlock credential in LSA Private Data (L$FaceIDHybridWinPassword),
which is encrypted by the Windows LSA subsystem in HKLM\\SECURITY\\Policy\\Secrets
and is readable ONLY by SYSTEM (e.g., LogonUI.exe), never as plaintext in HKLM\\SOFTWARE.
"""

import os
import sys
import ctypes
from ctypes import wintypes
from typing import Tuple

SECRET_NAME = "L$FaceIDHybridWinPassword"
REG_SUBKEY = r"SOFTWARE\FaceIDHybrid"
REG_FLAG_VALUE = "SecretConfigured"
REG_LEGACY_VALUE = "FallbackPassword"


def _store_lsa_secret_direct(secret_name: str, secret_value: str) -> Tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Chỉ hỗ trợ trên Windows"

    advapi32 = ctypes.windll.advapi32

    class LSA_UNICODE_STRING(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.USHORT),
            ("MaximumLength", wintypes.USHORT),
            ("Buffer", wintypes.LPWSTR),
        ]

    class LSA_OBJECT_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG),
            ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(LSA_UNICODE_STRING)),
            ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", wintypes.LPVOID),
            ("SecurityQualityOfService", wintypes.LPVOID),
        ]

    advapi32.LsaOpenPolicy.argtypes = [
        ctypes.POINTER(LSA_UNICODE_STRING),
        ctypes.POINTER(LSA_OBJECT_ATTRIBUTES),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.LsaOpenPolicy.restype = wintypes.LONG

    advapi32.LsaStorePrivateData.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(LSA_UNICODE_STRING),
        ctypes.POINTER(LSA_UNICODE_STRING),
    ]
    advapi32.LsaStorePrivateData.restype = wintypes.LONG

    advapi32.LsaClose.argtypes = [wintypes.HANDLE]
    advapi32.LsaClose.restype = wintypes.LONG

    advapi32.LsaNtStatusToWinError.argtypes = [wintypes.LONG]
    advapi32.LsaNtStatusToWinError.restype = wintypes.ULONG

    POLICY_CREATE_SECRET = 0x00000020
    obj_attr = LSA_OBJECT_ATTRIBUTES()
    obj_attr.Length = ctypes.sizeof(LSA_OBJECT_ATTRIBUTES)

    policy_handle = wintypes.HANDLE()
    status = advapi32.LsaOpenPolicy(None, ctypes.byref(obj_attr), POLICY_CREATE_SECRET, ctypes.byref(policy_handle))
    if status != 0:
        win_err = advapi32.LsaNtStatusToWinError(status)
        if win_err == 5:
            return False, "ACCESS_DENIED"
        return False, f"LsaOpenPolicy failed (WinError={win_err})"

    try:
        name_buf = ctypes.create_unicode_buffer(secret_name)
        us_name = LSA_UNICODE_STRING()
        us_name.Length = len(secret_name) * ctypes.sizeof(wintypes.WCHAR)
        us_name.MaximumLength = us_name.Length + ctypes.sizeof(wintypes.WCHAR)
        us_name.Buffer = ctypes.cast(name_buf, wintypes.LPWSTR)

        val_buf = ctypes.create_unicode_buffer(secret_value)
        us_val = LSA_UNICODE_STRING()
        us_val.Length = len(secret_value) * ctypes.sizeof(wintypes.WCHAR)
        us_val.MaximumLength = us_val.Length + ctypes.sizeof(wintypes.WCHAR)
        us_val.Buffer = ctypes.cast(val_buf, wintypes.LPWSTR)

        status = advapi32.LsaStorePrivateData(policy_handle, ctypes.byref(us_name), ctypes.byref(us_val))
        ctypes.memset(val_buf, 0, ctypes.sizeof(val_buf))
        if status != 0:
            win_err = advapi32.LsaNtStatusToWinError(status)
            if win_err == 5:
                return False, "ACCESS_DENIED"
            return False, f"LsaStorePrivateData failed (WinError={win_err})"
    finally:
        advapi32.LsaClose(policy_handle)

    _mark_secret_configured_and_cleanup_legacy()
    return True, "OK"


def _mark_secret_configured_and_cleanup_legacy() -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, REG_SUBKEY) as k:
        winreg.SetValueEx(k, REG_FLAG_VALUE, 0, winreg.REG_DWORD, 1)
        try:
            winreg.DeleteValue(k, REG_LEGACY_VALUE)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def is_windows_unlock_secret_configured() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REG_SUBKEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, REG_FLAG_VALUE)
            return int(val) == 1
    except Exception:
        return False


def store_windows_unlock_secret(secret_value: str) -> Tuple[bool, str]:
    """Store Windows unlock password in LSA Secret, elevating via UAC if needed."""
    if sys.platform != "win32":
        return False, "Chỉ hỗ trợ trên Windows"
    if not secret_value:
        return False, "Mật khẩu không được để trống"

    ok, err = _store_lsa_secret_direct(SECRET_NAME, secret_value)
    if ok:
        return True, "OK"
    if err != "ACCESS_DENIED":
        return False, err

    # Elevate via UAC using a DPAPI-protected temporary file (local machine scope)
    import tempfile
    import time
    from core.security import _dpapi_protect

    protected = _dpapi_protect(secret_value.encode("utf-8"))
    if not protected:
        return False, "Không thể mã hóa tạm thời bằng DPAPI để nâng quyền UAC"

    fd, tmp_path = tempfile.mkstemp(prefix="faceid_lsa_", suffix=".bin")
    os.close(fd)
    done_path = tmp_path + ".done"
    try:
        with open(tmp_path, "wb") as f:
            f.write(protected)

        if getattr(sys, "frozen", False):
            work_dir = os.path.dirname(os.path.abspath(sys.executable))
            args = f'--lsa-helper --from-dpapi "{tmp_path}" --done "{done_path}"'
        else:
            work_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            args = f'-m core.win_secret --from-dpapi "{tmp_path}" --done "{done_path}"'
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, args, work_dir, 0
        )
        if ret <= 32:
            return False, "Bạn đã hủy hoặc không cấp quyền Administrator!"

        for _ in range(30):
            if os.path.exists(done_path):
                with open(done_path, "r", encoding="utf-8") as df:
                    res = df.read().strip()
                if res == "OK":
                    return True, "OK"
                return False, res or "Không thể lưu LSA Secret"
            time.sleep(0.25)
        return False, "Hết thời gian chờ tiến trình Administrator"
    finally:
        for p in (tmp_path, done_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


def _cli_main() -> int:
    import argparse
    from core.security import _dpapi_unprotect

    parser = argparse.ArgumentParser(description="FaceID Windows LSA Secret Helper")
    parser.add_argument("--from-dpapi", required=True)
    parser.add_argument("--done", required=True)
    args = parser.parse_args()

    result_msg = "ERROR"
    try:
        with open(args.from_dpapi, "rb") as f:
            blob = f.read()
        raw = _dpapi_unprotect(blob)
        if not raw:
            result_msg = "DPAPI unprotect failed"
        else:
            secret_val = raw.decode("utf-8")
            ok, msg = _store_lsa_secret_direct(SECRET_NAME, secret_val)
            result_msg = "OK" if ok else msg
    except Exception as e:
        result_msg = str(e)
    finally:
        try:
            with open(args.done, "w", encoding="utf-8") as df:
                df.write(result_msg)
        except OSError:
            pass
    return 0 if result_msg == "OK" else 1


if __name__ == "__main__":
    raise SystemExit(_cli_main())

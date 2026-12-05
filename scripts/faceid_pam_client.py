#!/usr/bin/env python3
"""
faceid-pam-client - Client xac thuc cho pam_exec.so tren Linux (Ubuntu 24.04 LTS / Python 3.12).
Tuong thich hoan hao ca tren Linux (Unix Domain Socket) va Windows (TCP Loopback) de test.

Quy tac ma thoat (Exit Codes) cho pam_exec:
  Exit 0 : Xac thuc thanh cong (PAM_SUCCESS)
  Exit 1 : That bai hoac tu choi (PAM fallback sang Password prompt)
"""

import os
import sys
import json
import socket
import time

DEFAULT_SOCKET_PATH = "/run/faceid/faceid.sock"
DEFAULT_TCP_PORT = 8888


def get_pam_environment():
    """Lay thong tin user va service do Linux PAM truyen qua bien moi truong."""
    user = os.environ.get("PAM_USER", "")
    service = os.environ.get("PAM_SERVICE", "")
    
    # Neu chay test bang tay tren Terminal (khong qua PAM)
    if not user:
        if len(sys.argv) > 1:
            user = sys.argv[1]
        else:
            try:
                import pwd
                user = pwd.getpwuid(os.getuid()).pw_name
            except Exception:
                user = os.environ.get("USERNAME", "test")
    if not service:
        if len(sys.argv) > 2:
            service = sys.argv[2]
        else:
            service = "sudo"

    # Tren Ubuntu / GDM: ca man hinh dang nhap khoi dong (boot) va man hinh khoa tam thoi
    # deu mac dinh dung service name la 'gdm-password'.
    # Ta phan biet thong minh tren Linux: Neu user da co active graphical session (wayland hoac x11),
    # thi day chinh la Man hinh Khoa Tam Thoi -> ap dung chinh sach 'gnome-screensaver' (Khoa tam thoi).
    if service == "gdm-password" and user and sys.platform != "win32":
        try:
            import subprocess
            out = subprocess.check_output(["loginctl", "list-sessions", "--no-legend"], text=True, timeout=0.8)
            for line in out.strip().splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[2] == user:
                    sid = parts[0]
                    s_info = subprocess.check_output(["loginctl", "show-session", sid, "-p", "Type", "-p", "Class"], text=True, timeout=0.5)
                    if "Class=user" in s_info and ("Type=wayland" in s_info or "Type=x11" in s_info):
                        service = "gnome-screensaver"
                        break
        except Exception:
            pass

    return user, service


def _connect_daemon_socket(timeout: float = 20.0, retry_window_sec: float = 0.0) -> socket.socket:
    deadline = time.time() + max(0.0, retry_window_sec)
    last_err: Exception | None = None
    while True:
        if hasattr(socket, "AF_UNIX") and sys.platform != "win32":
            for sock_path in (DEFAULT_SOCKET_PATH, "/tmp/faceid.sock"):
                if os.path.exists(sock_path):
                    try:
                        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        s.settimeout(timeout)
                        s.connect(sock_path)
                        return s
                    except Exception as e:
                        last_err = e
                        try:
                            s.close()
                        except Exception:
                            pass
            # Neu dang retry cho Unix socket luc may Linux vua boot, cho them truoc khi thu TCP
            if time.time() < deadline:
                time.sleep(0.1)
                continue

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(("127.0.0.1", DEFAULT_TCP_PORT))
            return s
        except Exception as e:
            last_err = e
            try:
                s.close()
            except Exception:
                pass
            if time.time() < deadline:
                time.sleep(0.1)
                continue
            raise last_err


def query_daemon(user: str, service: str = "sudo", action: str = "auth") -> dict:
    """Ket noi toi Daemon va lang nghe ca su kien huong dan liveness theo thoi gian thuc."""
    s = None
    printed_messages = set()
    printed_list = []
    first_msg_time = None
    is_gdm = service in ("gdm-password", "gnome-screensaver")
    try:
        if action == "auth" and not is_gdm:
            init_msg = "Đang khởi động camera quét khuôn mặt..."
            print(init_msg, flush=True)
            printed_messages.add(init_msg)
            printed_list.append(init_msg)
            first_msg_time = time.time()

        retry_sec = 3.0 if action == "auth" else 0.0
        s = _connect_daemon_socket(timeout=20.0, retry_window_sec=retry_sec)
        req = {"action": action, "user": user, "service": service}
        if sys.platform == "win32" and action != "status":
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            if base_dir not in sys.path:
                sys.path.insert(0, base_dir)
            from core.security import get_or_create_ipc_token
            req["ipc_token"] = get_or_create_ipc_token()
        s.sendall((json.dumps(req) + "\n").encode("utf-8"))

        sock_file = s.makefile("r", encoding="utf-8")
        for line in sock_file:
            line = line.strip()
            if not line:
                continue
            msg_obj = json.loads(line)
            # Neu la su kien tien do hoac thu thach liveness, in ra man hinh ngay
            if msg_obj.get("event") == "progress":
                msg_text = msg_obj.get("message", "")
                if msg_text and msg_text not in printed_messages:
                    printed_messages.add(msg_text)
                    printed_list.append(msg_text)
                    if first_msg_time is None:
                        first_msg_time = time.time()
                    print(msg_text, flush=True)
            elif "status" in msg_obj:
                msg_obj["_printed_messages"] = printed_messages
                msg_obj["_printed_list"] = printed_list
                msg_obj["_first_msg_time"] = first_msg_time
                return msg_obj

        return {"status": "FAILED", "fallback": "PASSWORD", "_printed_messages": printed_messages, "_printed_list": printed_list, "_first_msg_time": first_msg_time}
    except Exception as e:
        return {"status": "UNAVAILABLE", "error": str(e), "_printed_messages": printed_messages, "_printed_list": printed_list, "_first_msg_time": first_msg_time}
    finally:
        if s:
            s.close()


def main():
    user, service = get_pam_environment()
    
    # Gui lenh toi Daemon
    res = query_daemon(user, service)
    status = res.get("status", "FAILED")
    printed = res.get("_printed_messages") or set()
    printed_list = res.get("_printed_list") or []
    first_msg_time = res.get("_first_msg_time")

    if status == "SUCCESS":
        matched_user = res.get("matched_user") or user
        is_masked = bool(res.get("masked", False))
        if is_masked:
            msg = f"Xác thực thành công ({matched_user}) đang đeo khẩu trang! Đang mở khóa..."
            notif_title = f"Xác thực thành công ({matched_user}) đang đeo khẩu trang"
        else:
            msg = f"Xác thực thành công ({matched_user})! Đang mở khóa..."
            notif_title = f"Xác thực thành công ({matched_user})"
        if msg not in printed:
            print(msg, flush=True)

        # Gui Desktop Notification xac nhan khi vao Desktop
        try:
            import subprocess
            uid_str = os.environ.get("PAM_UID", "1000")
            dbus_addr = f"unix:path=/run/user/{uid_str}/bus"
            subprocess.Popen([
                "notify-send", "-a", "Baymax", "-i", "security-high",
                notif_title,
                "Đã mở khóa máy tính an toàn."
            ], env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=dbus_addr), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

        # Toi uu thoi gian mo khoa: neu khop ngay chi giu 0.6s de thay dong "Xac thuc thanh cong...",
        # neu co canh bao truoc do thi cho du hang doi GNOME Shell (toi da 4.5s)
        if service in ("gdm-password", "gnome-screensaver"):
            prior_msgs = [m for m in printed_list if m != msg]
            if not prior_msgs:
                time.sleep(0.6)
            else:
                queue_sec = sum(max(2.0, len(m) * 0.048) for m in prior_msgs)
                elapsed = (time.time() - first_msg_time) if first_msg_time else 0.0
                wait_sec = min(4.5, max(0.6, (queue_sec - elapsed) + 0.6))
                time.sleep(wait_sec)
        else:
            time.sleep(0.15)
        sys.exit(0)  # PAM_SUCCESS
    elif status == "LOCKED_OUT":
        msg = "FaceID đã tạm khóa do thử sai nhiều lần. Vui lòng nhập mật khẩu"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)
    elif status in ("CAMERA_BUSY", "CAMERA_ERROR"):
        msg = res.get("message") or "Camera đang bận hoặc không thể mở. Vui lòng sử dụng mật mã dự phòng"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)
    elif status == "BYPASS":
        msg = "FaceID đang tạm tắt. Vui lòng nhập mật khẩu mở máy"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)
    elif status == "UNAVAILABLE":
        msg = "Không thể kết nối FaceID. Vui lòng nhập mật khẩu"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)
    elif status == "NOT_ENROLLED":
        msg = "Không nhận diện được khuôn mặt. Vui lòng nhập mật mã"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)
    else:
        # Cac truong hop FAILED -> Fallback password
        msg = res.get("message") or "Không nhận diện được khuôn mặt. Vui lòng nhập mật mã"
        if msg not in printed:
            print(msg, flush=True)
        sys.exit(1)


def handle_pwd_fail():
    """Khi nguoi dung nhap sai mat khau du phong:
    Neu ung dung FaceID dang BAT -> Hien thong bao huong dan tieng Viet.
    Neu ung dung dang TAT hoac Bypass -> Khong can thiep, giu nguyen nhu cu cua he thong.
    """
    try:
        res = query_daemon("nobody", action="status")
        if res.get("status") == "OK" and res.get("enabled", False):
            print("Mật khẩu không đúng. Vui lòng thử lại hoặc quét khuôn mặt.", flush=True)
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--on-pwd-fail":
        handle_pwd_fail()
    main()

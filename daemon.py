#!/usr/bin/env python3
"""
FaceID Authentication Daemon Entrypoint
Dung de khoi chay tien trinh FaceID Daemon chay ngam tren he thong Linux (systemd service).
"""

import os
import sys
import socket
import signal
import argparse

# Dam bao stdout/stderr luon ghi UTF-8 (tranh loi mojibake tieng Viet trong daemon.log tren Windows)
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _is_already_listening() -> bool:
    """Kiem tra nhanh (< 5ms) truoc khi import cv2/onnxruntime de tranh nap trung 136MB model."""
    if "--help" in sys.argv or "-h" in sys.argv:
        return False
    try:
        if sys.platform == "win32":
            with socket.create_connection(("127.0.0.1", 8888), timeout=0.15):
                return True
        else:
            for sp in ("/run/faceid/faceid.sock", "/tmp/faceid.sock"):
                if os.path.exists(sp):
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(0.15)
                    try:
                        s.connect(sp)
                        return True
                    finally:
                        s.close()
    except OSError:
        return False
    return False


if __name__ == "__main__" and _is_already_listening():
    sys.exit(0)

# Dam bao import duoc cac module trong thu muc goc cua du an
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from core.server import FaceIDDaemon, DEFAULT_SOCKET_PATH


def main():
    parser = argparse.ArgumentParser(description="FaceID Hybrid Authentication Daemon")
    parser.add_argument("--socket", type=str, default=DEFAULT_SOCKET_PATH, help="Duong dan Unix Domain Socket")
    parser.add_argument("--timeout", type=float, default=None, help="Thoi gian xac thuc toi da moi phien (mac dinh lay tu config.json)")
    parser.add_argument("--max-failures", type=int, default=None, help="So lan fail toi da truoc khi lockout (mac dinh lay tu config.json)")
    parser.add_argument("--lockout-sec", type=float, default=None, help="Thoi gian khoa tam thoi (mac dinh lay tu config.json)")
    args = parser.parse_args()

    daemon = FaceIDDaemon(
        socket_path=args.socket,
        max_failures=args.max_failures,
        lockout_duration_sec=args.lockout_sec,
        verify_timeout_sec=args.timeout,
        defer_model_load=True,
    )

    def sig_handler(sig, frame):
        print("\n[*] Nhan tin hieu dung (SIGINT/SIGTERM), dang giai phong tai nguyen...")
        daemon.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, sig_handler)

    print(f"[*] Dang khoi dong FaceID Daemon (PID: {os.getpid()})...")
    daemon.start()


if __name__ == "__main__":
    main()

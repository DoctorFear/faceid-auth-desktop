import os
import sys
import socket
import json

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    from core.fhs import get_socket_path
except Exception:
    get_socket_path = None

"""
Kich ban kiem thu do ben va kha nang chong chiu (Fuzz Testing) cho Unix / TCP Socket cua Daemon.
Kiem tra xem Daemon co bi crash, treo (freeze), hay ro ri thong tin khi nhan:
  1. Goi tin JSON meo mo (Malformed JSON)
  2. Goi tin cuc lon (Oversized Payload / Buffer Overflow Attempt)
  3. Path Traversal string trong username (../../etc/passwd)
  4. Du lieu byte nhi phan khong phai UTF-8 (Raw Random Bytes)
  5. Tan cong flood don dap (DoS Attack)
"""

TARGET_HOST = "127.0.0.1"
TARGET_PORT = 9876


def _open_daemon_socket(timeout: float = 2.0) -> socket.socket:
    """Ket noi toi FaceID Daemon (TCP tren Windows, Unix socket hoac TCP fallback tren Linux)."""
    if os.name != "nt" and hasattr(socket, "AF_UNIX") and get_socket_path is not None:
        sock_path = get_socket_path()
        if sock_path and os.path.exists(sock_path):
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(sock_path)
            return s
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((TARGET_HOST, TARGET_PORT))
    return s


def check_daemon_alive(timeout: float = 2.0) -> bool:
    """Kiem tra Daemon co dang chay va phan hoi lenh status hay khong."""
    try:
        s = _open_daemon_socket(timeout=timeout)
        try:
            s.sendall(b'{"action": "status"}\n')
            resp = s.recv(4096).decode("utf-8", errors="ignore").strip()
            return bool(resp)
        finally:
            s.close()
    except Exception:
        return False


def send_raw_payload(payload: bytes, desc: str) -> tuple[bool, str]:
    try:
        s = _open_daemon_socket(timeout=2.0)
    except Exception as e:
        print(f"  [FAIL] {desc} -> Khong the ket noi Daemon: {e}")
        return False, ""
    try:
        s.sendall(payload + b"\n")
        resp = s.recv(4096).decode("utf-8", errors="ignore").strip()
        if resp:
            print(f"  [PASS] {desc} -> Daemon phan hoi an toan: {resp[:60]}")
            return True, resp
        print(f"  [PASS] {desc} -> Daemon dong ket noi an toan (khong crash)")
        return True, ""
    except Exception as e:
        print(f"  [WARN] {desc} -> Exception: {e}")
        return False, ""
    finally:
        s.close()


def run_fuzz_tests() -> bool:
    print("==================================================")
    print("  BAT DAU FUZZ TESTING TREN SOCKET DAEMON")
    print("==================================================")

    if not check_daemon_alive():
        print(f"  [ERROR] Khong the ket noi toi FaceID Daemon ({TARGET_HOST}:{TARGET_PORT}).")
        print("          Hay khoi dong Daemon truoc (VD: python daemon.py) roi chay lai!")
        return False

    passed = 0
    total = 6

    # 1. Malformed JSON
    ok, _ = send_raw_payload(b"{'invalid_json': true,", "Test 1: Malformed JSON syntax")
    passed += int(ok)

    # 2. Path Traversal Attempt
    payload_pt = json.dumps({"action": "auth", "user": "../../../../etc/passwd"}).encode("utf-8")
    ok, _ = send_raw_payload(payload_pt, "Test 2: Path Traversal Username")
    passed += int(ok)

    # 3. SQL / Shell Injection chars
    payload_inj = json.dumps({"action": "auth", "user": "admin; rm -rf /; `whoami`"}).encode("utf-8")
    ok, _ = send_raw_payload(payload_inj, "Test 3: Shell Injection Characters")
    passed += int(ok)

    # 4. Oversized Payload (100 KB text)
    oversized = json.dumps({"action": "auth", "user": "A" * 100000}).encode("utf-8")
    ok, _ = send_raw_payload(oversized, "Test 4: Oversized 100KB Payload")
    passed += int(ok)

    # 5. Non-UTF-8 Raw Random Bytes
    ok, _ = send_raw_payload(b"\xff\xfe\x00\x01\x89\xab\xcd\xef", "Test 5: Non-UTF8 Binary Bytes")
    passed += int(ok)

    # 6. DoS Flood Test (20 requests lien tuc)
    print("  [*] Test 6: DoS Flood Protection (20 requests lien tuc)...")
    flood_blocked = 0
    for _ in range(20):
        try:
            s = _open_daemon_socket(timeout=0.5)
            try:
                s.sendall(json.dumps({"action": "auth", "user": "test"}).encode("utf-8") + b"\n")
                res = s.recv(1024).decode("utf-8", errors="ignore")
                if "RATE_LIMITED" in res:
                    flood_blocked += 1
            finally:
                s.close()
        except Exception:
            pass

    if flood_blocked > 0:
        print(f"  [PASS] DoS Flood: Da chan thanh cong {flood_blocked}/20 requests qua nguong!")
        passed += 1
    else:
        print("  [FAIL] DoS Flood: Khong chan duoc request nao (0/20 RATE_LIMITED)!")

    # Kiem tra suc khoe cuoi cung de chac chan Daemon van song sau khi bi fuzz
    still_alive = check_daemon_alive()
    if passed == total and still_alive:
        print(f"\n>>> KET QUA: PASS ({passed}/{total}) - DAEMON SONG SOT VA PHAN HOI TOT! <<<\n")
        return True

    print(f"\n>>> KET QUA: FAIL ({passed}/{total}, Daemon alive={still_alive}) <<<\n")
    return False


if __name__ == "__main__":
    sys.exit(0 if run_fuzz_tests() else 1)

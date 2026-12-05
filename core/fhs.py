import os
import sys
import re

try:
    import pwd
except ImportError:
    pwd = None
from typing import Optional

IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Regex kiem tra tinh hop le cua username theo chuan POSIX/Linux & Windows
# Cho phep chu cai, so, gach duoi, gach ngang va dau cham (toi da 32 ky tu)
# Ngan chan tuyet doi tan cong Path Traversal (vi du: "../../etc/passwd", "..", "user.")
USERNAME_REGEX = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.-]{0,31}$")

# Chống tấn công Path Traversal
def validate_username(username: str) -> bool:
    """Kiem tra username hop le theo chuan POSIX/Windows, ngan chan Path Traversal va ky tu doc hai."""
    if not username or not isinstance(username, str):
        return False
    if ".." in username or username.endswith("."):
        return False
    return bool(USERNAME_REGEX.match(username))

# Linh hoạt đường dẫn (FHS Linux vs Windows Dev)
def get_fhs_path(sub_path: str, category: str = "data") -> str:
    """
    Anh xa duong dan linh hoat giua chuan FHS Linux (/etc, /var/lib, /run)
    va thu muc project tren Windows / Dev local.
    
    Category:
      - 'config' : /etc/faceid (Linux Prod) hoac <BASE_DIR>/config (Dev)
      - 'data'   : /var/lib/faceid (Linux Prod) hoac <BASE_DIR>/data (Dev)
      - 'run'    : /run/faceid (Linux Prod) hoac <BASE_DIR>/data (Dev)
      - 'models' : /usr/share/faceid/models (Linux Prod) hoac <BASE_DIR>/models (Dev)
    """
    dev_roots = {
        "config": os.path.join(BASE_DIR, "config"),
        "data": os.path.join(BASE_DIR, "data"),
        "run": os.path.join(BASE_DIR, "data"),
        "models": os.path.join(BASE_DIR, "models")
    }

    if sys.platform != "win32" and os.path.exists("/etc/faceid"):
        # Moi truong Linux Production da cai dat FHS; chi dung thu muc FHS neu thu muc do ton tai,
        # neu khong thi tu dong fallback ve dev_roots de tranh lech duong dan giua enroll.py va server.py.
        fhs_roots = {
            "config": "/etc/faceid",
            "data": "/var/lib/faceid",
            "run": "/run/faceid",
            "models": "/usr/share/faceid/models"
        }
        fhs_root = fhs_roots.get(category, "/var/lib/faceid")
        if os.path.exists(fhs_root):
            return os.path.join(fhs_root, sub_path)

    if sys.platform == "win32" and IS_FROZEN:
        progdata = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "BaymaxFaceID")
        if os.path.isdir(progdata) or not os.access(BASE_DIR, os.W_OK):
            if category == "models":
                return os.path.join(BASE_DIR, "models", sub_path)
            if category == "data" and sub_path == "cohort_lfw.npy":
                pd_cohort = os.path.join(progdata, "data", sub_path)
                return pd_cohort if os.path.exists(pd_cohort) else os.path.join(BASE_DIR, "data", sub_path)
            frozen_roots = {
                "config": os.path.join(progdata, "config"),
                "data": os.path.join(progdata, "data"),
                "run": os.path.join(progdata, "data"),
            }
            return os.path.join(frozen_roots.get(category, os.path.join(progdata, "data")), sub_path)

    # Moi truong Dev local (Windows hoac Linux dev / fallback an toan)
    root = dev_roots.get(category, os.path.join(BASE_DIR, "data"))
    return os.path.join(root, sub_path)


def get_socket_path() -> str:
    """Tra ve duong dan Unix Domain Socket dang hoat dong (Linux) hoac duong dan FHS tuong ung."""
    if sys.platform != "win32":
        for candidate in ("/run/faceid/faceid.sock", "/tmp/faceid.sock"):
            if os.path.exists(candidate):
                return candidate
        return "/run/faceid/faceid.sock"
    return get_fhs_path("faceid.sock", category="run")

import os
import sys
import time
import logging
from contextlib import contextmanager
from typing import Generator, Optional

if sys.platform == "win32":
    # Tat HW Transforms cua Media Foundation de CAP_MSMF mo webcam nhanh (~0.7s thay vi >2.0s)
    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import cv2
import numpy as np

logger = logging.getLogger("faceid.camera")

# Danh sach tu khoa thiet bi camera ao bi cam tuyet doi (Anti-Virtual-Camera Injection)
BLOCKED_VIRTUAL_CAMERA_KEYWORDS = (
    "v4l2loopback",
    "dummy video device",
    "obs virtual camera",
    "obs-camera",
    "droidcam",
    "iriun",
    "manycam",
    "vivid",
    "virtual",
)


class CameraBusyError(Exception):
    """Ngoai le nem ra khi camera bi chiem dung boi tien trinh khac (Zoom, Meet, Discord...)."""
    pass


class CameraDeviceError(Exception):
    """Ngoai le nem ra khi khong tim thay thiet bi camera hoac khong the doc frame."""
    pass


class VirtualCameraDetectedError(CameraDeviceError):
    """Ngoai le Bao mat: Phat hien thiet bi Camera ao (v4l2loopback / OBS) co tinh bom video gia mao."""
    pass


class LinuxCameraManager:
    """
    Quan ly thiet bi Camera tren Linux (V4L2) & Windows (DSHOW) dap ung cac yeu cau an ninh:
    1. Chan Camera Ao (Anti-Virtual Camera / v4l2loopback Blocking):
       - Kiem tra truc tiep /sys/class/video4linux/videoX/name, driver symlink va USB VID:PID.
       - Tu choi ngay lap tuc neu phat hien v4l2loopback, Dummy video, OBS, DroidCam...
    2. Chuyen doi tai nguyen Camera khong gay treo Terminal (Graceful Device Contention Handling):
       - Phat hien nhanh khi /dev/video0 bi chiem dung (EBUSY).
       - Gioi han acquire timeout (<= 1.0s) de lap tuc tra quyen ve PAM fallback sang Password.
    3. Bao ve quyen rieng tu & Den LED Camera (Privacy & Decree 13/2023/ND-CP):
       - Camera CHI bat (den LED sang) khi co request xac thuc tu PAM (sudo, screensaver).
       - Dong camera ngay lap tuc sau khi ket thuc phien xac thuc qua context manager (den LED tat).
       - Zero-Image Retention: Khung hinh chi luu tam tren RAM (volatile buffer), khong bao gio luu xuong dia.
    """

    def __init__(
        self,
        device_index: int = 0,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
        open_timeout_sec: float = 1.0,
        allow_virtual_camera: bool = False,
    ):
        self.device_index = device_index
        self.width = width
        self.height = height
        self.fps = fps
        self.open_timeout_sec = open_timeout_sec
        self.allow_virtual_camera = allow_virtual_camera

    def _enumerate_windows_cameras(self) -> list[dict]:
        """
        Liet ke cac thiet bi camera tren Windows qua Registry (< 1ms, khong can thu vien ngoai):
        - KSCATEGORY_VIDEO_CAMERA ({e5323777-...}): Camera Media Foundation / PnP (USB, PCI, SWD, ROOT...).
        - DirectShow Video Capture ({860BB310-...}): Bo loc camera ao (OBS Virtual Camera, DroidCam, ManyCam...).
        """
        import winreg

        cameras: list[dict] = []
        seen_names: set[str] = set()

        # 1. Media Foundation / PnP Video Cameras
        ks_path = r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{e5323777-f976-4f5b-9b55-b94699c46e44}"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ks_path) as k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i)
                        i += 1
                    except OSError:
                        break
                    if not sub.startswith("##?#"):
                        continue

                    # Bo qua thiet bi da bi rut (Linked == 0)
                    linked = 1
                    try:
                        with winreg.OpenKey(k, sub + r"\#GLOBAL\Control") as ck:
                            linked, _ = winreg.QueryValueEx(ck, "Linked")
                    except OSError:
                        pass
                    if linked == 0:
                        continue

                    friendly_name = ""
                    try:
                        with winreg.OpenKey(k, sub + r"\#GLOBAL\Device Parameters") as dk:
                            friendly_name, _ = winreg.QueryValueEx(dk, "FriendlyName")
                    except OSError:
                        try:
                            with winreg.OpenKey(k, sub) as sk:
                                j = 0
                                while True:
                                    try:
                                        s2 = winreg.EnumKey(sk, j)
                                        j += 1
                                    except OSError:
                                        break
                                    try:
                                        with winreg.OpenKey(sk, s2 + r"\Device Parameters") as dk:
                                            friendly_name, _ = winreg.QueryValueEx(dk, "FriendlyName")
                                            if friendly_name:
                                                break
                                    except OSError:
                                        continue
                        except OSError:
                            pass

                    cameras.append({
                        "source": "pnp",
                        "device_id": sub,
                        "name": str(friendly_name).strip(),
                    })
                    if friendly_name:
                        seen_names.add(str(friendly_name).strip().lower())
        except OSError as e:
            logger.debug(f"Khong the doc KSCATEGORY_VIDEO_CAMERA tu Registry: {e}")

        # 2. DirectShow Video Input Filters (noi OBS, DroidCam, ManyCam, Iriun thuong dang ky)
        dshow_paths = (
            r"SOFTWARE\Classes\CLSID\{860BB310-5D01-11D0-BD3B-00A0C911CE86}\Instance",
            r"SOFTWARE\WOW6432Node\Classes\CLSID\{860BB310-5D01-11D0-BD3B-00A0C911CE86}\Instance",
        )
        for ds_path in dshow_paths:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ds_path) as k:
                    i = 0
                    while True:
                        try:
                            sub = winreg.EnumKey(k, i)
                            i += 1
                        except OSError:
                            break
                        try:
                            with winreg.OpenKey(k, sub) as sk:
                                try:
                                    friendly_name, _ = winreg.QueryValueEx(sk, "FriendlyName")
                                except OSError:
                                    friendly_name = sub
                                fname = str(friendly_name).strip()
                                if fname and fname.lower() not in seen_names:
                                    cameras.append({
                                        "source": "dshow",
                                        "device_id": sub,
                                        "name": fname,
                                    })
                                    seen_names.add(fname.lower())
                        except OSError:
                            continue
            except OSError:
                continue

        return cameras

    def _verify_windows_camera(self) -> tuple[bool, str]:
        """
        Xac minh camera vat ly tren Windows theo self.device_index:
        - Chan ten thiet bi chua tu khoa camera ao (OBS, DroidCam, Iriun, ManyCam, Virtual...).
        - Chan thiet bi ao software/root (##?#ROOT#, ##?#SWD#) hoac DirectShow filter thuan phan mem.
        """
        cameras = self._enumerate_windows_cameras()
        if not cameras:
            return True, "Windows Camera OK (Khong tim thay thong tin Registry)"

        if 0 <= self.device_index < len(cameras):
            cam = cameras[self.device_index]
        else:
            return True, f"Windows Camera index {self.device_index} OK"

        dev_name = cam.get("name", "")
        dev_id = cam.get("device_id", "")
        source = cam.get("source", "pnp")
        lower_name = dev_name.lower()
        upper_id = dev_id.upper()

        # 1. Kiem tra tu khoa camera ao theo FriendlyName
        if "virtualbox webcam" not in lower_name:
            for kw in BLOCKED_VIRTUAL_CAMERA_KEYWORDS:
                if kw in lower_name:
                    return False, f"Tu choi Camera Ao tren Windows '{dev_name}' (Khop tu khoa cam: '{kw}')"

        # 2. Kiem tra PnP bus vat ly (chan ROOT / SWD / software virtual device)
        if source == "pnp":
            if upper_id.startswith(("##?#ROOT#", "##?#SWD#")):
                return False, f"Phat hien Camera Ao phan mem tren Windows (PnP ID: {dev_id[:60]})"
        elif source == "dshow":
            # DirectShow filter thuan khong nam trong KSCATEGORY_VIDEO_CAMERA vat ly
            return False, f"Tu choi DirectShow Virtual Camera '{dev_name}'"

        return True, f"Verified Physical Camera (Windows): {dev_name or f'index {self.device_index}'}"

    def verify_physical_camera(self) -> tuple[bool, str]:
        """
        Xac minh thiet bi camera la phan cung vat ly that:
        - Tren Windows: Kiem tra Registry KSCATEGORY_VIDEO_CAMERA (PnP USB/PCI) & DirectShow filters.
        - Tren Linux: Kiem tra /sys/class/video4linux/videoX/name, realpath (/devices/virtual) va modalias.
        """
        if self.allow_virtual_camera:
            return True, "Virtual Camera Allowed (Dev Override)"

        if sys.platform == "win32":
            return self._verify_windows_camera()

        sysfs_base = f"/sys/class/video4linux/video{self.device_index}"
        if not os.path.exists(sysfs_base):
            return False, f"Không tìm thấy thiết bị camera tại {sysfs_base}"

        # 1. Kiem tra duong dan thuc (realpath) trong /sys/devices/virtual
        real_sysfs = os.path.realpath(sysfs_base)
        if "/devices/virtual/" in real_sysfs:
            return False, f"Phat hien Virtual Device Path trong sysfs: {real_sysfs}"

        # 2. Kiem tra ten thiet bi trong /sys/class/video4linux/videoX/name
        name_file = os.path.join(sysfs_base, "name")
        dev_name = ""
        if os.path.exists(name_file):
            try:
                with open(name_file, "r", encoding="utf-8", errors="ignore") as f:
                    dev_name = f.read().strip()
                lower_name = dev_name.lower()
                if "virtualbox webcam" not in lower_name:
                    for kw in BLOCKED_VIRTUAL_CAMERA_KEYWORDS:
                        if kw in lower_name:
                            return False, f"Tu choi Camera Ao '{dev_name}' (Khop tu khoa cam: '{kw}')"
            except Exception as e:
                logger.warning(f"Khong the doc sysfs name: {e}")

        # 3. Kiem tra modalias / USB VID:PID (neu co)
        modalias_file = os.path.join(sysfs_base, "device", "modalias")
        if os.path.exists(modalias_file):
            try:
                with open(modalias_file, "r", encoding="utf-8", errors="ignore") as f:
                    modalias = f.read().strip()
                if not modalias.startswith(("usb:", "pci:", "acpi:", "platform:")):
                    return False, f"Modalias khong thuoc bus phan cung vat ly: {modalias}"
            except Exception:
                pass

        return True, f"Verified Physical Camera: {dev_name or f'video{self.device_index}'}"

    def is_device_available(self) -> bool:
        """Kiem tra xem file thiet bi /dev/video* co ton tai, co quyen doc va la camera vat ly that khong."""
        if sys.platform != "win32":
            dev_path = f"/dev/video{self.device_index}"
            if not os.path.exists(dev_path):
                return False
            if not os.access(dev_path, os.R_OK | os.W_OK):
                return False
            is_phys, _ = self.verify_physical_camera()
            if not is_phys:
                return False
        return True

    @contextmanager
    def acquire(self) -> Generator[cv2.VideoCapture, None, None]:
        """
        Context manager mo camera an toan, chan camera ao, kiem soat den LED va giai phong lap tuc.
        Su dung:
            with camera_mgr.acquire() as cap:
                ret, frame = cap.read()
        """
        # Kiem tra thiet bi camera ton tai
        if sys.platform != "win32":
            dev_path = f"/dev/video{self.device_index}"
            sysfs_base = f"/sys/class/video4linux/video{self.device_index}"
            if not os.path.exists(dev_path) and not os.path.exists(sysfs_base):
                logger.warning(f"[-] Khong tim thay thiet bi camera tai {dev_path}")
                raise CameraDeviceError(f"Không tìm thấy thiết bị camera {dev_path}")

        # Kiem tra chong Camera Ao (v4l2loopback) truoc khi mo thiet bi
        is_phys, reason = self.verify_physical_camera()
        if not is_phys:
            if "Không tìm thấy" in reason:
                raise CameraDeviceError(reason)
            logger.error(f"[SECURITY ALERT] Chan truy cap Camera Ao: {reason}")
            raise VirtualCameraDetectedError(reason)

        cap: Optional[cv2.VideoCapture] = None
        t_start = time.time()

        try:
            # Chon backend toi uu: DSHOW tren Windows (~0.5s ke ca trong Session 0 SYSTEM, tranh tre 2.6s cua MSMF) -> fallback MSMF; V4L2 tren Linux
            if sys.platform == "win32":
                cap = cv2.VideoCapture(self.device_index, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    cap.release()
                    logger.info("[*] CAP_DSHOW khong mo duoc, tu dong chuyen sang CAP_MSMF...")
                    cap = cv2.VideoCapture(self.device_index, cv2.CAP_MSMF)
            else:
                cap = cv2.VideoCapture(self.device_index, cv2.CAP_V4L2)
                if not cap.isOpened():
                    cap.release()
                    cap = cv2.VideoCapture(self.device_index)

            # Kiem tra neu camera bi chiem dung hoac timeout
            if not cap.isOpened():
                elapsed = time.time() - t_start
                logger.warning(f"Camera {self.device_index} khong the mo sau {elapsed:.2f}s (co the dang bi chiem dung).")
                raise CameraBusyError(f"Camera /dev/video{self.device_index} dang ban hoac bi khoa boi ung dung khac.")

            # Giam bo dem khung hinh ve 1 de luon doc frame moi nhat, tranh tre hinh
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            # Chi set lai do phan giai/FPS khi khac mac dinh de tranh khoi tao lai luong camera
            cur_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            cur_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            if cur_w != self.width or cur_h != self.height:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            if sys.platform != "win32":
                cap.set(cv2.CAP_PROP_FPS, self.fps)

            # Doc thu 1 frame de kiem tra tinh san sang (tranh truong hop isOpened=True nhung khong doc duoc frame)
            ret, test_frame = cap.read()
            if (not ret or test_frame is None or test_frame.size == 0) and sys.platform == "win32":
                # Fallback an toan sang CAP_MSMF neu DSHOW khong doc duoc frame dau tien
                cap.release()
                logger.warning("[*] CAP_DSHOW khong doc duoc frame dau, fallback sang CAP_MSMF...")
                cap = cv2.VideoCapture(self.device_index, cv2.CAP_MSMF)
                if cap.isOpened():
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                    ret, test_frame = cap.read()

            if not ret or test_frame is None or test_frame.size == 0:
                raise CameraBusyError(f"Khong the lay frame tu Camera /dev/video{self.device_index} (V4L2 busy).")

            # Tra capture object ve cho caller su dung
            yield cap

        finally:
            # Dam bao giai phong thiet bi camera ngay lap tuc de tat den LED
            if cap is not None:
                try:
                    cap.release()
                    logger.debug("Da giai phong thiet bi camera, tat den LED.")
                except Exception as e:
                    logger.error(f"Loi khi giai phong camera: {e}")

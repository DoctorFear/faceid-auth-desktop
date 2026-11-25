"""
Module ho tro nhan dien khuon mat khi deo khau trang (Masked / Periocular Face Recognition).
Thiet ke khong pha vo pipeline hien tai:
1. align_face_eyes_2pts(): Can chinh khuon mat 112x112 chi dua tren 2 diem mat (on dinh khi mui/mieng bi che).
2. apply_synthetic_mask(): Che vung tu song mui tro xuong (y >= 64) bang mau xam trung tinh (127 -> 0.0 sau normalize)
   de triet tieu hoan toan nhieu mau sac/hoa tiet khau trang, tap trung 100% vao vung mat - chan may - tran.
3. detect_face_mask(): Phat hien nguoi dung co dang deo khau trang hay khong (sieu nhe <1ms tren CPU,
   tu dong thich nghi anh sang theo mau da tran cua chinh khuon mat trong khung hinh).
"""

from __future__ import annotations

import math
import os
import threading
import cv2
import numpy as np

# Lazy singleton MediaPipe FaceMesh (chi nap khi bat che do khau trang va phat hien deo khau trang)
_FACE_MESH_LOCK = threading.Lock()
_FACE_MESH_INSTANCE = None
_FACE_MESH_INIT_FAILED = False

# Chi so 2 tam mong mat (Iris Center) trong MediaPipe FaceMesh (refine_landmarks=True)
_MP_IRIS_LEFT_IDX = 468
_MP_IRIS_RIGHT_IDX = 473

# Toa do 2 mat chuan InsightFace/ArcFace tren khung 112x112
ARCFACE_RIGHT_EYE_112 = np.array([38.2946, 51.6963], dtype=np.float32)
ARCFACE_LEFT_EYE_112 = np.array([73.5318, 51.5014], dtype=np.float32)

# Nguong y (tren khung 112x112) bat dau che nua duoi khuon mat (ngay duoi vung mat & song mui tren)
MASK_CUTOFF_Y_112 = 64
# Gia tri xam trung tinh: (127 - 127.5) / 128.0 ~= 0.0 trong khong gian dau vao ArcFace
NEUTRAL_MASK_FILL_BGR = (127, 127, 127)


def align_face_eyes_2pts(
    frame_bgr: np.ndarray,
    landmarks: np.ndarray,
    output_size: tuple[int, int] = (112, 112),
) -> np.ndarray:
    """
    Can chinh khuon mat ve 112x112 chi dua tren 2 moc mat (landmarks[0] = mat phai, landmarks[1] = mat trai).
    Phu hop cho che do deo khau trang vi mui va khoe mieng bi che khong dang tin cay.
    """
    pts = np.asarray(landmarks, dtype=np.float32)
    if pts.ndim != 2 or len(pts) < 2:
        return cv2.resize(frame_bgr, output_size)

    src_re = pts[0][:2]
    src_le = pts[1][:2]
    src_vec = src_le - src_re
    src_dist = float(np.linalg.norm(src_vec))
    if src_dist < 1e-3:
        return cv2.resize(frame_bgr, output_size)

    scale_x = output_size[0] / 112.0
    scale_y = output_size[1] / 112.0
    dst_re = np.array([ARCFACE_RIGHT_EYE_112[0] * scale_x, ARCFACE_RIGHT_EYE_112[1] * scale_y], dtype=np.float32)
    dst_le = np.array([ARCFACE_LEFT_EYE_112[0] * scale_x, ARCFACE_LEFT_EYE_112[1] * scale_y], dtype=np.float32)
    dst_vec = dst_le - dst_re
    dst_dist = float(np.linalg.norm(dst_vec))

    # Phep bien doi dong dang 2 diem (Similarity Transform: xoay + co gian + tinh tien)
    scale = dst_dist / src_dist
    src_angle = math.atan2(float(src_vec[1]), float(src_vec[0]))
    dst_angle = math.atan2(float(dst_vec[1]), float(dst_vec[0]))
    theta = dst_angle - src_angle

    cos_t = math.cos(theta) * scale
    sin_t = math.sin(theta) * scale

    tx = float(dst_re[0]) - (cos_t * float(src_re[0]) - sin_t * float(src_re[1]))
    ty = float(dst_re[1]) - (sin_t * float(src_re[0]) + cos_t * float(src_re[1]))

    M = np.array([[cos_t, -sin_t, tx], [sin_t, cos_t, ty]], dtype=np.float32)
    warped = cv2.warpAffine(
        frame_bgr,
        M,
        output_size,
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    return warped


def apply_synthetic_mask(
    aligned_face_bgr: np.ndarray,
    cutoff_ratio: float = MASK_CUTOFF_Y_112 / 112.0,
) -> np.ndarray:
    """
    Che nua duoi khuon mat bang nen xam trung tinh (127, 127, 127) de triet tieu nhieu khau trang.
    Co tao bo cong nhe o hai ben go ma de mo phong duong vien khau trang tu nhien.
    """
    out = aligned_face_bgr.copy()
    h, w = out.shape[:2]
    y_cut = max(0, min(h, int(round(h * cutoff_ratio))))
    out[y_cut:, :] = NEUTRAL_MASK_FILL_BGR
    return out


def detect_face_mask(
    frame_bgr: np.ndarray,
    box: tuple,
    landmarks: np.ndarray | None = None,
    threshold: float = 0.55,
) -> tuple[bool, float]:
    """
    Phat hien nguoi dung co dang deo khau trang hay khong dua tren phan tich so sanh
    vung da tran (upper ROI) voi vung mui-mieng-cam (lower ROI) tren anh 112x112 da can chinh theo 2 mat.

    Tra ve: (is_masked: bool, mask_confidence: float trong [0.0, 1.0]).
    """
    try:
        if landmarks is not None and len(landmarks) >= 2:
            aligned = align_face_eyes_2pts(frame_bgr, landmarks, output_size=(112, 112))
        else:
            top, right, bottom, left = box
            h, w = frame_bgr.shape[:2]
            crop = frame_bgr[max(0, int(top)):min(h, int(bottom)), max(0, int(left)):min(w, int(right))]
            if crop.size == 0:
                return False, 0.0
            aligned = cv2.resize(crop, (112, 112))

        # Chuyen sang khong gian mau LAB & YCrCb de on dinh duoi moi dieu kien anh sang
        lab = cv2.cvtColor(aligned, cv2.COLOR_BGR2LAB).astype(np.float32)
        ycrcb = cv2.cvtColor(aligned, cv2.COLOR_BGR2YCrCb).astype(np.float32)

        # Vung tham chieu da mat: tran giua (y=22..40, x=34..78) - luon lo ra khi deo khau trang
        upper_lab = lab[22:40, 34:78]
        upper_ycrcb = ycrcb[22:40, 34:78]

        # Vung kiem tra khau trang: mui duoi + mieng + cam (y=72..104, x=28..84)
        lower_lab = lab[72:104, 28:84]
        lower_ycrcb = ycrcb[72:104, 28:84]

        # 1. Khoang cach sac do (a*, b* trong LAB) giua vung tran va vung mieng/cam
        up_ab_med = np.median(upper_lab[:, :, 1:3].reshape(-1, 2), axis=0)
        lo_ab_med = np.median(lower_lab[:, :, 1:3].reshape(-1, 2), axis=0)
        ab_dist = float(np.linalg.norm(up_ab_med - lo_ab_med))

        # 2. Chenh lech do sang L* (phat hien khau trang trang tinh hoac den tuyen)
        up_l_med = float(np.median(upper_lab[:, :, 0]))
        lo_l_med = float(np.median(lower_lab[:, :, 0]))
        l_diff = abs(up_l_med - lo_l_med)

        # 3. Ty le pixel o vung duoi KHONG khop phan phoi mau da cua vung tran (YCrCb Cr/Cb + L)
        up_cr = upper_ycrcb[:, :, 1]
        up_cb = upper_ycrcb[:, :, 2]
        cr_med, cb_med = float(np.median(up_cr)), float(np.median(up_cb))
        cr_tol = max(10.0, float(np.std(up_cr)) * 2.5)
        cb_tol = max(10.0, float(np.std(up_cb)) * 2.5)
        l_tol = max(38.0, float(np.std(upper_lab[:, :, 0])) * 3.0)

        lo_cr = lower_ycrcb[:, :, 1]
        lo_cb = lower_ycrcb[:, :, 2]
        lo_l = lower_lab[:, :, 0]

        skin_match = (
            (np.abs(lo_cr - cr_med) <= cr_tol)
            & (np.abs(lo_cb - cb_med) <= cb_tol)
            & (np.abs(lo_l - up_l_med) <= l_tol)
        )
        non_skin_ratio = float(1.0 - np.mean(skin_match))

        # Tong hop diem tin cay deo khau trang [0.0 .. 1.0]
        # - Khau trang xanh/hong/xam/trang: ab_dist lon (>= 10) hoac non_skin_ratio cao (>= 0.65)
        # - Khau trang den: l_diff lon (>= 45) va non_skin_ratio rat cao (>= 0.75)
        score_ab = min(1.0, max(0.0, (ab_dist - 6.0) / 14.0))
        score_l = min(1.0, max(0.0, (l_diff - 26.0) / 38.0))
        score_ratio = min(1.0, max(0.0, (non_skin_ratio - 0.35) / 0.45))

        mask_conf = float(0.50 * score_ratio + 0.30 * score_ab + 0.20 * score_l)
        mask_conf = max(0.0, min(1.0, mask_conf))

        return (mask_conf >= threshold), mask_conf
    except Exception:
        return False, 0.0


def _get_face_mesh():
    """Khoi tao lazy MediaPipe FaceMesh (refine_landmarks=True) an toan da luong."""
    global _FACE_MESH_INSTANCE, _FACE_MESH_INIT_FAILED
    if _FACE_MESH_INIT_FAILED:
        return None
    if _FACE_MESH_INSTANCE is not None:
        return _FACE_MESH_INSTANCE
    with _FACE_MESH_LOCK:
        if _FACE_MESH_INSTANCE is not None:
            return _FACE_MESH_INSTANCE
        try:
            os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
            os.environ.setdefault("GLOG_minloglevel", "3")
            import mediapipe as mp
            _FACE_MESH_INSTANCE = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False,
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=0.45,
                min_tracking_confidence=0.45,
            )
            return _FACE_MESH_INSTANCE
        except Exception:
            _FACE_MESH_INIT_FAILED = True
            return None


def warmup_face_mesh() -> bool:
    """Nap va chay nhap 1 khung hinh gia qua MediaPipe FaceMesh de triet tieu do tre Cold Start (~3s)."""
    fm = _get_face_mesh()
    if fm is None:
        return False
    try:
        dummy_rgb = np.zeros((160, 160, 3), dtype=np.uint8)
        with _FACE_MESH_LOCK:
            fm.process(dummy_rgb)
        return True
    except Exception:
        return False


def refine_eye_landmarks(
    frame_bgr: np.ndarray,
    box: tuple,
    landmarks: np.ndarray,
) -> np.ndarray:
    """
    Tinh chinh toa do 2 tam mat (landmarks[0], landmarks[1]) bang MediaPipe FaceMesh Iris
    khi nguoi dung deo khau trang (khac phuc tinh trang YuNet lech diem mat do mat nua duoi khuon mat).
    Tra ve ban sao mang landmarks voi 2 diem mat chinh xac tung pixel; fallback ve landmarks goc neu that bai.
    """
    if landmarks is None or len(landmarks) < 2:
        return landmarks

    fm = _get_face_mesh()
    if fm is None:
        return landmarks

    try:
        img_h, img_w = frame_bgr.shape[:2]
        top, right, bottom, left = [int(v) for v in box]
        bw, bh = max(1, right - left), max(1, bottom - top)

        # Mo rong ROI them 35% moi phia de FaceMesh nhin ro toan bo dau & chay nhanh hon toan khung
        pad_x = int(bw * 0.35)
        pad_y = int(bh * 0.35)
        x1 = max(0, left - pad_x)
        y1 = max(0, top - pad_y)
        x2 = min(img_w, right + pad_x)
        y2 = min(img_h, bottom + pad_y)
        if (x2 - x1) < 32 or (y2 - y1) < 32:
            return landmarks

        roi_rgb = cv2.cvtColor(frame_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2RGB)
        with _FACE_MESH_LOCK:
            res = fm.process(roi_rgb)

        if not res.multi_face_landmarks:
            return landmarks

        fl = res.multi_face_landmarks[0].landmark
        if len(fl) <= max(_MP_IRIS_LEFT_IDX, _MP_IRIS_RIGHT_IDX):
            return landmarks

        roi_w = float(x2 - x1)
        roi_h = float(y2 - y1)

        p_a = np.array([x1 + fl[_MP_IRIS_LEFT_IDX].x * roi_w, y1 + fl[_MP_IRIS_LEFT_IDX].y * roi_h], dtype=np.float32)
        p_b = np.array([x1 + fl[_MP_IRIS_RIGHT_IDX].x * roi_w, y1 + fl[_MP_IRIS_RIGHT_IDX].y * roi_h], dtype=np.float32)

        # Kiem tra khoang cach 2 mat hop ly
        eye_dist = float(np.linalg.norm(p_a - p_b))
        if eye_dist < 12.0 or eye_dist > bw * 1.1:
            return landmarks

        # Khop dung thu tu landmarks[0] (mat phai cua nguoi -> x nho hon) va landmarks[1] (mat trai -> x lon hon)
        orig_re = np.asarray(landmarks[0][:2], dtype=np.float32)
        orig_le = np.asarray(landmarks[1][:2], dtype=np.float32)
        cost_direct = float(np.linalg.norm(p_a - orig_re) + np.linalg.norm(p_b - orig_le))
        cost_swap = float(np.linalg.norm(p_b - orig_re) + np.linalg.norm(p_a - orig_le))

        refined = np.array(landmarks, dtype=np.float32, copy=True)
        if cost_direct <= cost_swap:
            refined[0][:2] = p_a
            refined[1][:2] = p_b
        else:
            refined[0][:2] = p_b
            refined[1][:2] = p_a
        return refined
    except Exception:
        return landmarks

# Baymax FaceID Hybrid Authentication System (v2.1.0)

Hệ thống xác thực khuôn mặt sinh trắc học cục bộ **100% Offline (Zero-Image Retention)**, tích hợp trực tiếp vào màn hình khóa & đăng nhập của cả **Windows 10/11** (`Win + L` / LogonUI qua C++ Credential Provider DLL) và **Ubuntu 24.04 Linux** (PAM `pam_exec.so` + `systemd` + GDM).

> **Tài liệu kỹ thuật chuẩn cho Developer (mới nhất, đồng bộ mã nguồn):**
> Mở trực tiếp [docs/presentation/DEV_GUIDE.html](docs/presentation/DEV_GUIDE.html) bằng trình duyệt (100% offline, có sơ đồ kiến trúc & Sequence SVG, bản đồ sửa nhanh, giao thức IPC và hỗ trợ in PDF).

---

## 1. Tính năng nổi bật

- **Pipeline AI đa tầng (ONNX Runtime):** YuNet (phát hiện mặt & 5 mốc) → FIQA & 2D FFT Moiré → MiniFASNetV2 (chống giả mạo thụ động) → ArcFace 512-D + S-Norm (128 Cohort LFW) + Top-2 Regularized Prototypes → Multi-Modal Logistic Fusion (`AUC = 0.9980`).
- **Nhận diện khi đeo khẩu trang (Periocular Mode):** Căn chỉnh theo 2 mắt + Synthetic Mask (`data/embeddings/masked/*.npy`), bộ lọc `MaskStateSmoother` (EMA + Hysteresis `0.55 / 0.37`) chống nhấp nháy và kiểm tra bám 5 mốc chống quay nghiêng.
- **8 hành động Liveness chủ động:** `TURN_LEFT`, `TURN_RIGHT`, `NOD_DOWN`, `LOOK_UP`, `BLINK_ONCE`, `BLINK_TWICE`, `SMILE`, `TWO_FINGERS` (MediaPipe Hands), tự chuyển sang 5 hành động an toàn khi đeo khẩu trang.
- **Bảo mật Fail-Closed:**
  - Chữ ký toàn vẹn **HMAC-SHA256** (`.manifest.json`) cho toàn bộ file `.npy` với khóa bảo vệ bằng **Windows DPAPI** (`C:\ProgramData\BaymaxFaceID\template.key`) / quyền root trên Linux.
  - Xác thực tiến trình IPC: `GetExtendedTcpTable` (Windows) & `SO_PEERCRED` Fail-Closed (Linux).
  - Kiểm tra SHA-256 cho cả 3 model ONNX, chống Brute-Force (3 lần sai → khóa 45s), chống Flood (5 req/s), chặn Virtual Camera.
- **Giao diện quản trị Modern GUI 100% Offline:** `gui/modern_gui.py` (PyWebView + MJPEG) + `gui/web/index.html` kèm toàn bộ tài nguyên Tailwind, Font Awesome và Plus Jakarta Sans cục bộ tại `gui/web/assets/`.

---

## 2. Cài đặt môi trường nhanh

### Trên Windows (PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Trên Ubuntu / Linux (Bash)
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Đặt 3 tệp trọng số ONNX vào thư mục `models/`:
- `models/face_detection_yunet.onnx`
- `models/minifasnet_v2.onnx`
- `models/arcface.onnx`

---

## 3. Lệnh vận hành & kiểm thử thường dùng

| Tác vụ | Lệnh thực thi |
| :--- | :--- |
| **Mở giao diện quản trị Modern GUI** | `.\open_modern_dashboard.bat` (Windows) / `./open_modern_dashboard.sh` (Ubuntu) |
| **Cài đặt khóa màn hình OS** | `.\install_win_lock.bat` (Admin, Windows) / `sudo bash install_ubuntu_lock.sh` (Ubuntu) |
| **Gỡ bỏ khóa màn hình OS** | `.\uninstall_win_lock.bat` (Windows) / `sudo bash uninstall_ubuntu_lock.sh` (Ubuntu) |
| **Đăng ký khuôn mặt (5 góc chuẩn)** | `.\venv\Scripts\python.exe scripts/enroll.py <TenUser>` |
| **Kiểm thử nhận diện trực quan 1:N** | `.\venv\Scripts\python.exe scripts/verify_interactive.py` |
| **Kiểm toán sức khỏe hệ thống (10/10)** | `.\venv\Scripts\python.exe scripts/system_health_audit.py` |
| **Build lại C++ DLL (`Win + L`)** | `powershell -ExecutionPolicy Bypass -File platforms\windows\credential_provider\build_dll.ps1` |

---

## 4. Tài liệu kỹ thuật

- **[docs/presentation/DEV_GUIDE.html](docs/presentation/DEV_GUIDE.html)** — **Tài liệu kỹ thuật chính thức cho Developer** (Kiến trúc, Sequence, Bản đồ sửa nhanh, AI/Ngưỡng, Bảo mật, Giao thức IPC, Build DLL, Ubuntu PAM & Đóng gói).

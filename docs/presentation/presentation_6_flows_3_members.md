# Kịch Bản Thuyết Trình (10 Phút) & Live Demo (5 Phút) — Nhóm 3 Thành Viên
**Đề tài:** Baymax FaceID Hybrid Authentication System (v2.1.0) — Xác thực Khuôn mặt Sinh trắc học Đa nền tảng (Windows `Win + L` & Ubuntu PAM)  
**Slide trình chiếu:** [presentation_slides.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/presentation/presentation_slides.html) (**12 Slides**)  
**Tài liệu kỹ thuật tham chiếu:** [DEV_GUIDE.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/presentation/DEV_GUIDE.html)

---

## 0. Checklist Chuẩn Bị Trước Giờ G (10 Phút Trước Khi Lên Bảng)

| STT | Hạng mục kiểm tra | Lệnh / Thao tác chuẩn bị | Người phụ trách |
| :-: | :--- | :--- | :---: |
| 1 | **Đóng app chiếm webcam** (Zoom, Meet, OBS, Camera Windows) | Tránh lỗi `CAMERA_BUSY` lúc demo | TV1 |
| 2 | **Kiểm tra Daemon & Camera sẵn sàng** | `.\venv\Scripts\python.exe scripts\faceidctl status` (`DANG HOAT DONG` + `SAN SANG`) | TV1 |
| 3 | **Kiểm tra mẫu chính chủ & mật khẩu LSA** | Đảm bảo user (`Son`) có `Son.npy` + `masked/Son.npy` và đã liên kết mật khẩu Windows | TV1 + TV2 |
| 4 | **Chuẩn bị đạo cụ Live Demo** | 1 **khẩu trang** sạch + 1 **điện thoại mở sẵn ảnh chân dung chính chủ** | TV2 |
| 5 | **Mở sẵn 3 cửa sổ gọn trên máy** | 1) Trình duyệt mở [presentation_slides.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/presentation/presentation_slides.html) (F11 toàn màn hình).<br>2) **PowerShell** tại `C:\Users\ADMIN\faceid-auth-desktop` (chữ `16–18pt`).<br>3) Mở sẵn `Modern GUI` (thu nhỏ dưới taskbar để gọi nhanh ở phần Demo). | TV3 |
| 6 | **Plan B nếu trình chiếu online** | Nếu share màn hình qua Zoom/Meet (bị Windows che đen màn hình `Win + L`), chuẩn bị sẵn video 20s quay bằng điện thoại. | TV1 |

---

## PHẦN 1: THUYẾT TRÌNH TỔNG QUAN DỰ ÁN (10 PHÚT — 12 SLIDES)

> **Nguyên tắc:** Nói liền mạch từ Slide 1 đến Slide 12, **không nhảy qua VS Code hay Terminal giữa chừng** để tránh cháy giờ. Mỗi thành viên phụ trách ~3 phút.

### Mở đầu — Giới thiệu & Bài toán (`1 phút` — Chung / TV1)
- **Slide 1 — Trang bìa & Tech Stack cốt lõi (`15s`):**
  > *"Kính chào thầy, hôm nay nhóm em xin trình bày đồ án **Baymax FaceID Hybrid** — hệ thống xác thực khuôn mặt sinh trắc học đa nền tảng cho Windows 10/11 và Ubuntu 24.04, sử dụng YuNet, MiniFASNetV2, ArcFace ONNX trên CPU, tích hợp C++ COM DLL, Linux PAM, PyWebView Offline và bảo mật DPAPI/HMAC/LSA Secret."*
- **Slide 2 — Đặt vấn đề, Mục tiêu & So sánh (`45s`):**
  > *"Thực tế Windows Hello hay các giải pháp thương mại đòi hỏi camera hồng ngoại (IR) đắt tiền hoặc đẩy dữ liệu lên Cloud gây lo ngại quyền riêng tư. Nhóm xây dựng Baymax FaceID với 3 mục tiêu: **(1)** chạy 100% trên webcam RGB phổ thông (0đ phần cứng thêm); **(2)** xử lý hoàn toàn cục bộ offline; và **(3)** tích hợp trực tiếp vào màn hình khóa `Win + L` lẫn Ubuntu PAM, chống giả mạo đa lớp."*

### Thành viên 1 — Hạ tầng OS & Giao tiếp IPC (`2 phút 50 giây`)
- **Slide 3 — Kiến trúc 4 tầng & Daemon Preloading (`1 phút`):**
  > *"Hệ thống gồm 4 tầng: Tầng tích hợp OS (`Win + L` DLL & Ubuntu PAM) → Daemon Server (`core/server.py`) → AI Pipeline → Lưu trữ an toàn. Nhờ cơ chế **Daemon Preloading**, 3 mô hình ONNX (~135 MB) và template được nạp sẵn vào RAM lúc khởi động máy, giúp mở khóa phản hồi gần như tức thì (~0.6–1.5s) mà không phải load lại model."*
- **Slide 4 — Tích hợp OS: Windows & Ubuntu (`1 phút`):**
  > *"Trên Windows, khi bấm `Win + L`, hệ điều hành chuyển sang Winlogon Secure Desktop cô lập mọi cửa sổ Python. Nhóm viết COM Credential Provider C++ 64-bit (`SampleV2CredentialProvider.dll`) nạp trong `LogonUI.exe`. Khi mặt khớp, DLL đọc mật khẩu Windows đã liên kết an toàn từ **Windows LSA Secret** (chỉ quyền `SYSTEM` đọc được, không hardcode mật khẩu giả) để đóng gói Kerberos mở khóa tự động. Trên Ubuntu, nhóm tích hợp qua `pam_exec.so` và `systemd` cho `gdm-password`, `gnome-screensaver`, `sudo`, `polkit-1`."*
- **Slide 5 — Giao thức IPC & Policy ngữ cảnh (`50s`):**
  > *"Client OS giao tiếp với Daemon qua JSON-Lines: Windows dùng TCP Loopback `127.0.0.1:8888` kèm xác thực đường dẫn `System32\LogonUI.exe` và **`ipc_token`** DPAPI; Linux dùng Unix Socket với `SO_PEERCRED` (tắt cổng TCP phụ ở mode `production`). Daemon tra `config/policy.json` để áp dụng ngưỡng riêng theo từng ngữ cảnh: `Win + L` mở nhanh, còn `sudo` / đăng nhập khởi động kiểm soát chặt hơn."*

### Thành viên 2 — Dữ liệu Sinh trắc học & Lõi AI (`3 phút 15 giây`)
- **Slide 6 — Đăng ký khuôn mặt & Chống FAR Inflation (`1 phút`):**
  > *"Ở khâu đăng ký (`enroll.py`), người dùng xoay theo 5 góc chuẩn (thẳng, trái, phải, ngẩng, cúi). Nếu lưu tràn lan nhiều vector sẽ gây **FAR Inflation** (tăng nhận nhầm người lạ), nên nhóm dùng **Spherical K-Means** nén về đúng **5 vector đại diện** (`k=5`, 512-D chuẩn hóa L2). Hệ thống cũng tạo thêm bộ mẫu đeo khẩu trang giả lập vào `masked/`, và chặn không cho đeo khẩu trang khi chụp mẫu gốc."*
- **Slide 7 — Pipeline AI 6 chốt kiểm soát (`1 phút 15s`):**
  > *"Mỗi khung hình đi qua 6 chốt: **(1)** `YuNet` dò mặt và 5 mốc; **(2)** `FIQA` kiểm tra độ nét, độ sáng, góc mặt 3D; **(3)** **2D FFT** phát hiện vân sọc Moiré từ màn hình điện thoại; **(4)** `MiniFASNetV2` chống giả mạo thụ động (`PAD ≥ 0.60`); **(5)** `ArcFace` trích xuất vector 512-D; và **(6)** **S-Norm Fusion** chuẩn hóa theo 128 khuôn mặt Cohort rồi hợp nhất bằng Logistic Regression (`AUC = 1.0000`). Đạt ngưỡng `0.68` mới mở khóa."*
- **Slide 8 — Nhánh Khẩu trang & Active Liveness (`1 phút`):**
  > *"Khi bật chế độ khẩu trang, `core/mask_utils.py` dùng **EMA + Hysteresis** (vào `0.55`, thoát `0.37`) tránh nhấp nháy, rồi căn chỉnh theo **2 điểm mắt** vùng mắt–trán (Periocular) với sàn bảo vệ (`0.52`/`0.58`). Kết hợp **Active Liveness** gồm 8 cử động ngẫu nhiên tính theo độ lệch tương đối `Delta` để chống ảnh tĩnh và video phát lại."*

### Thành viên 3 — Bảo mật, Đóng gói & Kiểm thử (`3 phút`)
- **Slide 9 — Bảo mật STRIDE & Quyền riêng tư (`1 phút 15s`):**
  > *"Theo mô hình STRIDE: mọi file `.npy` lẫn `config.json`, `policy.json` đều được ký **HMAC-SHA256** (`.manifest.json` & `.config_manifest.json`). Khóa HMAC và `ipc_token` bảo vệ bằng **Windows DPAPI** kèm khóa NTFS `icacls`; mật khẩu Windows cất trong **LSA Secret**. `RateLimiter` khóa tạm `45s` sau `3` lần sai và giới hạn `5 req/s` **riêng theo từng client** chống DoS chéo. Toàn bộ ảnh chỉ xử lý trên RAM (**Zero-Image Retention**), đáp ứng Nghị định 13/2023 và GDPR."*
- **Slide 10 — Dashboard Offline & Đóng gói triển khai (`50s`):**
  > *"Nhóm xây dựng **Modern GUI** chạy 100% offline trên PyWebView để quản lý khuôn mặt, theo dõi thông số AI qua MJPEG, chỉnh chính sách Hot-Reload và xem Audit Log. Khi đóng gói phát hành (`PyInstaller --onedir` + `Inno Setup` thành `BaymaxFaceID_Setup.exe`), app tự tách vùng cài đặt chỉ đọc ở `Program Files` và vùng dữ liệu ở `%PROGRAMDATA%` (tương tự gói `.deb` chuẩn FHS trên Ubuntu)."*
- **Slide 11 — Kết quả kiểm thử & Giới hạn (`50s`):**
  > *"Kiểm thử tự động: **`system_health_audit.py` đạt 10/10 hạng mục** và **`fuzz_socket.py` đạt 6/6 kịch bản tấn công**. Về giới hạn, do dùng webcam RGB thường nên cần ánh sáng tối thiểu để đạt FIQA và có thể gặp thách thức với mặt nạ silicone 3D siêu thực — luôn có cơ chế **Fail-Closed** chuyển về mật khẩu hệ thống. Sau đây nhóm xin chuyển sang phần Live Demo 5 phút."*
- **Slide 12 — Lộ trình Live Demo 5 phút (`15s`):** Chuyển màn hình sang Terminal/Desktop để bắt đầu 4 kịch bản demo liền mạch.

---

## PHẦN 2: LIVE DEMO TẬP TRUNG (5 PHÚT — 4 KỊCH BẢN LIỀN MẠCH)

| STT | Thời lượng | Người demo | Thao tác thực tế trước thầy |
| :-: | :-: | :-: | :--- |
| **1** | **1.5 phút** | **TV1** | Chạy `.\venv\Scripts\python.exe scripts\faceidctl status` &rarr; Bấm **`Win + L`** che camera 2s (thấy cảnh báo & fallback mật khẩu thật) &rarr; Bỏ tay nhìn thẳng mở khóa vào Desktop. |
| **2** | **2.0 phút** | **TV2** | Mở **Modern GUI → Tab Kiểm Tra Camera**: Mặt trần (**5 chấm vàng**) &rarr; Đeo khẩu trang (**2 chấm mắt**, vẫn nhận diện) &rarr; Làm **1 cử động Liveness** &rarr; Đưa **ảnh điện thoại** vào bị MiniFASNet/2D FFT chặn. |
| **3** | **1.0 phút** | **TV3** | Ngay trên **Modern GUI**: Đổi mức bảo mật (**Hot-Reload**) &rarr; Mở **Tab Nhật Ký & Bảo Mật** chỉ dòng log vừa ghi từ Demo 1 & 2. |
| **4** | **0.5 phút** | **TV3** | Trên PowerShell: chạy `.\venv\Scripts\python.exe scripts\system_health_audit.py` (**10/10 PASS**) chốt toàn hệ thống. |

### Demo Dự Phòng (Chỉ mở khi thầy hỏi thêm ở phần Q&A)
- **Code Walkthrough trên VS Code:** Mở `CSampleCredential.cpp`, `core/server.py`, `core/security.py`, `core/mask_utils.py`.
- **`scripts/enroll.py DemoTest`:** Minh họa chặn khẩu trang khi đăng ký mẫu gốc.
- **`eval/fuzz_socket.py`:** Minh họa 6/6 kịch bản fuzzing socket IPC.
- **Video 20s `Win + L`:** Dùng nếu trình chiếu online bị Windows che đen Secure Desktop.

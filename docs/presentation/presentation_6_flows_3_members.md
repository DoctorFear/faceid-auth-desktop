# Kịch Bản Thuyết Trình & Live Demo 6 Flow (Nhóm 3 Người — 15 Phút)
**Đề tài:** Baymax FaceID Hybrid Authentication System (v2.1.0) — Xác thực Khuôn mặt Sinh trắc học Đa nền tảng (Windows `Win + L` & Ubuntu PAM)  
**Tài liệu kỹ thuật chính thức:** [DEV_GUIDE.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/DEV_GUIDE.html)

---

## 0. Checklist Chuẩn Bị Trước Giờ G (15 Phút Trước Khi Lên Bảng)

| STT | Hạng mục kiểm tra | Lệnh / Thao tác chuẩn bị | Người phụ trách |
| :-: | :--- | :--- | :---: |
| 1 | **Đóng mọi app chiếm webcam** (Zoom, Teams, OBS, Camera Windows) | Tránh lỗi `CAMERA_BUSY` lúc demo | TV1 |
| 2 | **Kiểm tra Daemon & Camera sẵn sàng** | `.\venv\Scripts\python.exe scripts\faceidctl status` (`DANG HOAT DONG` + `SAN SANG`) | TV1 |
| 3 | **Kiểm tra mẫu chính chủ đã đăng ký** | Đảm bảo user (`Son`) có đủ `Son.npy` + `masked/Son.npy` và mở được `Win + L` | TV1 + TV2 |
| 4 | **Chuẩn bị đạo cụ Live Demo** | 1 **khẩu trang** sạch + 1 **điện thoại mở sẵn ảnh chân dung chính chủ** | TV2 |
| 5 | **Mở sẵn 3 cửa sổ trên máy tính** | 1) **VS Code** mở sẵn 6 tab (`CSampleCredential.cpp`, `core/server.py`, `scripts/enroll.py`, `core/mask_utils.py`, `core/security.py`, `gui/modern_gui.py`, chữ `16pt`).<br>2) **PowerShell** tại `C:\Users\ADMIN\faceid-auth-desktop` (chữ `16–18pt`).<br>3) Trình duyệt mở sẵn [DEV_GUIDE.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/DEV_GUIDE.html). | TV3 |
| 6 | **Kiểm tra máy chiếu với `Win + L`** | Test trước qua HDMI. Nếu thuyết trình qua Zoom/Meet (bị che màn hình `Win + L`), chuẩn bị sẵn video 20s quay bằng điện thoại làm Plan B. | TV1 |

---

## 1. Bảng Phân Công Tổng Thể (2 Flow / Thành Viên — ~5 Phút / Người)

| Thành viên | Cặp Flow phụ trách | Mục trên `DEV_GUIDE.html` | Code mở trên VS Code | Live Demo trực tiếp |
| :--- | :--- | :--- | :--- | :--- |
| **Thành viên 1** *(OS & IPC)* | **Flow 1:** Cài đặt, Khởi động nền & Vòng đời<br>**Flow 2:** Xác thực Mở khóa OS (`Win + L` & PAM) | Mục `01`, `02`, `04`, `07`, `08` | `CSampleCredential.cpp` (`L67`, `L204`, `L361`)<br>`core/server.py` (`L675–L706`) | `faceidctl status` → `Win + L` mở khóa thật + thử che mặt fallback mật khẩu |
| **Thành viên 2** *(Dữ liệu & AI)* | **Flow 3:** Đăng ký, Nén Template & Thu hồi<br>**Flow 4:** Pipeline AI, Khẩu trang & Liveness | Mục `04` (`4.2`), `05` | `scripts/enroll.py` (`L83`, `L116`, `L507`)<br>`core/mask_utils.py` (`L88`, `L152`, `L221`) | Chặn khẩu trang lúc `enroll.py` → Tab Camera (5 chấm ↔ 2 chấm, Liveness, Spoof ảnh điện thoại) |
| **Thành viên 3** *(Bảo mật & QA)* | **Flow 5:** Bảo mật STRIDE, Khóa & Fail-Closed<br>**Flow 6:** Modern GUI Offline, Audit & Kiểm toán | Mục `03`, `06`, `07.3`, `10` | `core/security.py` (`L27`, `L155`, `L331`, `L355`)<br>`gui/modern_gui.py` (`L144`, `L373`, `L792`) | GUI Offline + Hot-Reload + Audit Log → `DEV_GUIDE.html` (Mục `03`) → `system_health_audit.py` + `fuzz_socket.py` |

> **Nguyên tắc trình bày xuyên suốt:** Mỗi thành viên nói đủ 4 trục: **Ý nghĩa → Trình chiếu `DEV_GUIDE.html` → Giải thích Code trong IDE → Live Demo**, và **nhắc đến file nào là giải thích luôn công dụng/ý nghĩa của file đó**.

---

## 1B. Bản Đồ Toàn Bộ Các Loại Demo & Phân Công Ai Demo (7 Chính + 3 Dự Phòng)

| Mã Demo | Người demo | Loại Demo | Thao tác / Lệnh cụ thể & Kết quả cần chỉ cho thầy |
| :---: | :---: | :--- | :--- |
| **Demo 1A** | **Thành viên 1** | CLI Trạng thái hệ thống | Chạy `.\venv\Scripts\python.exe scripts\faceidctl status` → chứng minh Daemon chạy nền (`ONSTART`), công tắc BẬT, Camera sẵn sàng. |
| **Demo 1B** | **Thành viên 1** | Mở khóa OS thật (`Win + L`) | Nhấn `Win + L` → che camera 2–3s (hiện *"Chưa thấy khuôn mặt..."* & Fail-Closed mật khẩu) → nhìn thẳng mở khóa vào Desktop. |
| **Demo 2A** | **Thành viên 2** | Ràng buộc Enroll (`enroll.py`) | Chạy `.\venv\Scripts\python.exe scripts\enroll.py DemoTest` → đeo khẩu trang, bấm `Space`, xoay trái → bị khóa chụp & cảnh báo tiếng Việt → `ESC` thoát. |
| **Demo 2B** | **Thành viên 2** | Tab Camera Modern GUI (MJPEG) | Mở `.\open_modern_dashboard.bat` → Tab Camera: Mặt trần (**5 chấm vàng**) ↔ Khẩu trang (khóa **2 chấm mắt**) → 1 cử động Liveness → đưa ảnh điện thoại vào bị MiniFASNet/FFT chặn → bấm **Tắt Camera**. |
| **Demo 3A** | **Thành viên 3** | Modern GUI Offline & Audit Log | Chỉ giao diện chạy mượt không Wi-Fi, đổi 3 mức bảo mật (Hot-Reload), bấm thử `#deleteFaceModal` rồi **Hủy**, mở Tab **Nhật ký bảo mật** xem log vừa sinh từ Demo 1 & 2. |
| **Demo 3B** | **Thành viên 3** | Tài liệu Dev (`DEV_GUIDE.html`) | Mở Mục `03`, bấm lọc theo **Người 1 / Người 2 / Người 3** & loại file, tìm `DPAPI`, chỉ nút **In / Xuất PDF**. |
| **Demo 3C** | **Thành viên 3** | Kiểm toán & Fuzzing (Terminal) | Chạy `scripts\system_health_audit.py` (**10/10 PASS**) và `eval\fuzz_socket.py` (**6/6 PASS**). |

### Demo Dự Phòng (Chỉ dùng khi sự cố hoặc thầy hỏi thêm ở phần Q&A)
- **Video 20s `Win + L` (TV1):** Phát nếu thuyết trình online qua Zoom/Meet (bị Windows che đen màn hình Secure Desktop).
- **`scripts/verify_interactive.py` (TV2):** Cửa sổ OpenCV HUD thay thế nếu Tab Camera của Modern GUI gặp sự cố.
- **`scripts/faceidctl test` / `faceid_pam_client.py` (TV1):** Chạy minh họa nếu thầy hỏi về mô phỏng luồng PAM Linux trả Exit Code `0` / `1`.

---

## 2. Chi Tiết Kịch Bản 6 Flow

---

### THÀNH VIÊN 1 (00:00 – 05:00) — Hạ Tầng Hệ Thống & Tích Hợp OS

#### FLOW 1: Cài Đặt, Khởi Động Nền & Vòng Đời Hệ Thống (00:00 – 02:30)

1. **Ý nghĩa & Trình chiếu `DEV_GUIDE.html` (Mục `01`, `02`, `08`):**
   - **Tại sao cần Daemon Preloading (Mục `02` — Hình 1):**
     > *"Hệ thống sử dụng 3 tệp trọng số mạng nơ-ron trong thư mục `models/` gồm: `face_detection_yunet.onnx` (phát hiện mặt & 5 điểm mốc), `minifasnet_v2.onnx` (chống giả mạo ảnh/màn hình) và `arcface.onnx` (trích xuất vector 512 chiều). Tổng dung lượng ~135MB nên nếu mỗi lần mở khóa mới nạp lại sẽ rất chậm. Vì vậy nhóm dùng `daemon.py` — file entrypoint khởi chạy tiến trình nền duy nhất — gọi vào `core/server.py` (lõi IPC Server điều phối pipeline AI). Khi khởi động, nó đối chiếu mã băm **SHA-256** lưu trong `config/config.json` (file cấu hình hạ tầng & chữ ký model) để chống tráo model độc hại, rồi nạp sẵn cả 3 model vào RAM."*
   - **Cài đặt đa nền tảng (Mục `01` & `08`):**
     > *"Trên Windows, file `build_dll.ps1` (script PowerShell gọi trình biên dịch MinGW `w64devkit` 64-bit) biên dịch mã nguồn C++ thành `SampleV2CredentialProvider.dll` — thư viện COM 64-bit tích hợp vào màn hình khóa Windows. Tiếp theo, `install_win_lock.bat` (script cài đặt xin quyền Admin UAC) chép DLL vào `C:\Windows\System32\`, nạp Registry và tạo Scheduled Task `FaceID_Hybrid_Daemon` chạy ở chế độ **`ONSTART`** dưới quyền `SYSTEM`, giúp Daemon sẵn sàng trước cả màn hình đăng nhập đầu tiên và mở camera nhanh qua `CAP_DSHOW` (~0.6s). Chiều gỡ bỏ là `uninstall_win_lock.bat`.*
     >
     > *Trên Ubuntu 24.04, `install_ubuntu_lock.sh` (script triển khai Ubuntu) cài module PAM, đồng bộ `/var/lib/faceid` và cài `platforms/linux/service/faceid-auth.service` — file cấu hình dịch vụ `systemd` chạy với `Group=video` và `DeviceAllow=char-video4linux rw` để mở `/dev/video0` ổn định (chiều gỡ là `uninstall_ubuntu_lock.sh`). Ngoài ra, khi mở giao diện lần đầu chưa cài khóa OS, `gui/modern_gui.py` (backend giao diện PyWebView) tự bật hộp thoại Onboarding gọi UAC hoặc `pkexec` / fallback `sudo -S`."*
2. **Demo nhanh vòng đời (`scripts/faceidctl`) — ~35 giây:**
   ```powershell
   .\venv\Scripts\python.exe scripts\faceidctl status
   ```
   > *"Đây là đầu ra của `scripts/faceidctl` — công cụ dòng lệnh (CLI) quản trị vòng đời hệ thống gồm 14 lệnh như `start/stop/restart`, `enable-autostart/disable-autostart`, và `on/off` để chuyển nhanh sang chế độ `BYPASS` mật khẩu mà không cần tắt Daemon."*

---

#### FLOW 2: Xác Thực Mở Khóa OS Đầu-Cuối (`Win + L` & Ubuntu PAM) (02:30 – 05:00)

1. **Ý nghĩa & Trình chiếu `DEV_GUIDE.html` (Mục `04` Sequence Diagram & Mục `07` IPC):**
   > *"Khi bấm `Win + L`, Windows chuyển sang môi trường bảo mật cô lập **Winlogon Secure Desktop** (`LogonUI.exe`), mọi cửa sổ Python đều bị chặn. Vì vậy nhóm dùng 3 file C++ trong `platforms/windows/credential_provider/`: `common.h` (định nghĩa 13 trường UI và nhãn chữ trên màn hình khóa), `CSampleProvider.cpp` (đăng ký ô **Baymax Authentication** và đặt làm mặc định), và `CSampleCredential.cpp` (kết nối TCP Winsock2 tới `127.0.0.1:8888` và mở khóa tự động).*
   >
   > *Ở đầu bên kia, `core/server.py` (máy chủ IPC) xác thực quyền tiến trình gọi qua `GetExtendedTcpTable` + kiểm tra đường dẫn `C:\Windows\System32\LogonUI.exe` & `ipc_token` trên Windows (hoặc `SO_PEERCRED` trên Linux), tra `config/policy.json` — file cấu hình chính sách bảo mật theo ngữ cảnh (`windows-unlock` mở nhanh khi `Win + L`, `windows-logon` / `sudo` chặt hơn). Trên Ubuntu, `scripts/faceid_pam_client.py` (client trung gian cho PAM `pam_exec.so`) giao tiếp qua Unix Socket `/run/faceid/faceid.sock` và trả Exit Code `0` hoặc `1`."*
2. **Code Walkthrough trực tiếp trên VS Code (~45 giây):**
   - **Tab 1 — [CSampleCredential.cpp](file:///C:/Users/ADMIN/faceid-auth-desktop/platforms/windows/credential_provider/CSampleCredential.cpp):**
     - Dòng `204` (`QueryFaceIDDaemon`): mở TCP non-blocking timeout `400ms` (không bao giờ làm đơ màn `Win + L`), tự phân biệt `windows-unlock` vs `windows-logon`.
     - Dòng `361` (`"event": "progress"`): đọc từng dòng trạng thái từ Daemon và gọi `SetFieldString` cập nhật UI tiếng Việt thời gian thực.
     - Dòng `67` (`GetStoredWindowsPassword`): đọc mật khẩu Windows đã liên kết từ **Windows LSA Secret (`L$FaceIDHybridWinPassword`)** (chỉ `SYSTEM` đọc được), đóng gói Kerberos cho `lsass.exe` và xóa RAM bằng `SecureZeroMemory`.
   - **Tab 2 — [server.py](file:///C:/Users/ADMIN/faceid-auth-desktop/core/server.py#L675-L706):**
     - Dòng `675–706` (`send_progress`): đầu gửi tiến trình phía Python (*"Camera đã bật..."*, *"Chưa thấy khuôn mặt..."*, *"Vui lòng nhìn thẳng..."*, *"Đã thấy khuôn mặt — Đang quét xác thực..."*).
3. **Live Demo 1 — Mở khóa `Win + L` thật (~50 giây):**
   - Nhấn **`Win + L`** → bấm phím cách chọn **Baymax Authentication**.
   - **Che camera 2–3s:** chỉ dòng *"Chưa thấy khuôn mặt..."* và giải thích cơ chế **Fail-Closed** (gõ mật khẩu dự phòng ngay nếu cần).
   - **Bỏ tay ra nhìn thẳng:** chỉ dòng *"Đã thấy khuôn mặt — Đang quét xác thực danh tính..."* → **tự động mở khóa vào Desktop**.
   - *Chuyển mic sang TV2.*

---

### THÀNH VIÊN 2 (05:00 – 10:30) — Vòng Đời Khuôn Mặt & Trí Tuệ Nhân Tạo

#### FLOW 3: Đăng Ký Khuôn Mặt, Nén Template & Thu Hồi Danh Tính (05:00 – 07:30)

1. **Ý nghĩa & Trình chiếu `DEV_GUIDE.html` (Mục `04` mục `4.2` & Mục `05` FAR Inflation):**
   > *"Chất lượng mẫu đầu vào quyết định độ an toàn của nhận diện. Nếu lưu 30 vector rời rạc rồi lấy `max`, xác suất khớp nhầm tăng gấp 30 lần (**FAR Inflation**: $1 - (1-p)^N \approx N \cdot p$). Vì vậy `scripts/enroll.py` (kịch bản đăng ký khuôn mặt 5 góc tự động) phối hợp với `core/embedder.py` (module trích xuất vector ArcFace 512 chiều) và `core/mask_utils.py` (module xử lý vùng mắt–trán khi đeo khẩu trang) để ép lộ đủ mắt–mũi–miệng lúc chụp, nén bằng **Spherical K-Means** về đúng **5 Pose Prototypes** theo ngưỡng chuẩn trong `core/constants.py` (file Single Source of Truth chứa toàn bộ hằng số hệ thống). Sau đó lưu song song 2 bộ mẫu tách biệt: `data/embeddings/<user>.npy` (5 vector mặt trần) và `data/embeddings/masked/<user>.npy` (5 vector Synthetic Mask), kèm chữ ký bảo vệ tại `data/embeddings/.manifest.json`."*
2. **Code Walkthrough trực tiếp trên VS Code (~45 giây):**
   - **Tab 3 — [enroll.py](file:///C:/Users/ADMIN/faceid-auth-desktop/scripts/enroll.py):**
     - Dòng `507` (`check_full_face_visible`): bắt buộc đủ 5 mốc YuNet đúng thứ tự `mắt < mũi < miệng`, `det_conf ≥ 0.70`, chặn tức thì nếu `raw_mask_conf ≥ 0.42` (kể cả khi quay nghiêng trái/phải); đồng thời chặn nếu phát hiện người thứ 2 đứng cạnh có diện tích `> 55%`.
     - Dòng `83` (`consolidate_templates_to_k_prototypes`) & dòng `116` (`save_user_embeddings_atomic`): nén Spherical K-Means về `k=5`, ghi nguyên tử (`tempfile` + `os.fsync` + `os.replace`, `allow_pickle=False`) và ký HMAC.
   - *Nhắc đồng bộ thu hồi:* Trên `gui/web/index.html` (giao diện Dashboard), Modal `#deleteFaceModal` gọi `delete_face()` trong `gui/modern_gui.py` để xóa cả 2 file `.npy` và gỡ chữ ký HMAC (đáp ứng quyền xóa dữ liệu theo NĐ 13/2023).
3. **Live Demo — Chặn Khẩu Trang Lúc Enroll (~45 giây):**
   ```powershell
   .\venv\Scripts\python.exe scripts\enroll.py DemoTest
   ```
   - Đeo khẩu trang, bấm `Space`, nhìn thẳng và xoay nhẹ sang trái → chỉ hệ thống **khóa chụp** và hiện cảnh báo tiếng Việt. Bấm `ESC` thoát sạch.

---

#### FLOW 4: Pipeline AI, Nhận Diện Khẩu Trang & Liveness Động (07:30 – 10:30)

1. **Ý nghĩa & Trình chiếu `DEV_GUIDE.html` (Mục `05`):**
   > *"Trên webcam RGB không có hồng ngoại, hệ thống dùng **6 chốt kiểm soát AI liên hoàn trong RAM**:*
   > 1. *`core/detector.py` (module bọc `YuNet`): định vị mặt & 5 mốc, sắp xếp diện tích giảm dần để khóa đúng chủ thể đứng gần camera nhất.*
   > 2. *`core/fiqa.py` (đánh giá chất lượng & chống màn hình): lọc ảnh mờ/lệch góc và dùng **2D FFT Moiré** quét đỉnh phổ Prominence (`r ∈ [8, 58]`) bắt lưới màn hình điện thoại.*
   > 3. *`core/mask_utils.py` (xử lý khẩu trang): phát hiện đeo khẩu trang và khóa trạng thái ổn định.*
   > 4. *`core/liveness.py` (thử thách cử động sống): **8 hành động** (quay trái/phải, cúi/ngẩng, chớp mắt 1/2 lần, cười, giơ chữ V qua MediaPipe Hands); nếu đang đeo khẩu trang tự chuyển sang **5 hành động an toàn khẩu trang (`MASK_SAFE_ACTIONS`)**.*
   > 5. *`core/anti_spoof.py` (module bọc `MiniFASNetV2`): chống giả mạo thụ động qua kết cấu da (ngưỡng `0.60`, làm mượt `3` khung hình).*
   > 6. *`core/embedder.py` + `core/fusion.py` (hợp nhất đa phương thức): tính **Top-2 Regularized** (`0.70·s_(1) + 0.30·s_(2)`), chuẩn hóa đối xứng **S-Norm** dựa trên `data/cohort_lfw.npy` (128 khuôn mặt thật LFW chống Doddington's Zoo), rồi đưa qua trọng số Logistic Regression tại `config/fusion_model.json` (`AUC = 1.0000`, `EER = 0.0000`).*
   >
   > *3 mức bảo mật (`Linh hoạt / Tiêu chuẩn / Nghiêm ngặt`) và độ bù ngưỡng khẩu trang `-0.05` (sàn `sim ≥ 0.52`, `decision ≥ 0.58`) được đồng bộ tại `core/constants.py` — chỉ áp dụng khi đeo khẩu trang, mặt trần giữ 100% ngưỡng gốc."*
2. **Code Walkthrough trực tiếp trên VS Code (~45 giây):**
   - **Tab 4 — [mask_utils.py](file:///C:/Users/ADMIN/faceid-auth-desktop/core/mask_utils.py):**
     - Dòng `88` (`apply_synthetic_mask`): phủ xám trung tính `(127, 127, 127)` từ `y ≥ 64/112` để loại bỏ màu sắc/họa tiết khẩu trang.
     - Dòng `152` (`detect_face_mask`): kiểm tra kép khung 112×112 + vùng bám 5 điểm mốc, giới hạn trần dung sai (`cr_tol, cb_tol ≤ 18`) tránh tóc mai và góc nghiêng.
     - Dòng `221` (`class MaskStateSmoother`): bộ lọc **EMA (`α = 0.35`) + Hysteresis** (vào `≥ 0.55`, thoát `≤ 0.37`), triệt tiêu nhấp nháy 5 chấm ↔ 2 chấm mắt.
3. **Live Demo 2 — Tab Camera trên Modern GUI (~70 giây):**
   - Mở `.\open_modern_dashboard.bat` → Tab **Kiểm tra Camera** (stream MJPEG nội bộ từ `gui/modern_gui.py`):
     - **Mặt trần:** thấy rõ **5 chấm vàng** & độ khớp danh tính.
     - **Đeo khẩu trang:** chuyển dứt khoát sang **2 chấm mắt**, khóa chắc không nhấp nháy, vẫn nhận diện đúng. Tháo khẩu trang → về 5 chấm vàng.
     - **Liveness & Spoof:** thử 1 hành động Liveness; đưa **ảnh trên màn hình điện thoại** vào trước camera → bị MiniFASNetV2 / FFT Moiré từ chối.
   - **Bấm Tắt Camera** sau khi demo xong để nhả webcam. *Chuyển mic sang TV3.*

---

### THÀNH VIÊN 3 (10:30 – 15:00) — An Ninh Bảo Mật, Quản Trị Offline & Kiểm Toán

#### FLOW 5: Bảo Mật Đa Tầng (STRIDE), Quản Lý Khóa & Phòng Thủ Fail-Closed (10:30 – 12:30)

1. **Ý nghĩa & Trình chiếu `DEV_GUIDE.html` (Mục `06`):**
   > *"Hệ thống tuân thủ nguyên tắc **Fail-Closed**: mọi rủi ro về chữ ký, quyền tiến trình, camera bận hay giả mạo đều trả về `fallback: "PASSWORD"`.*
   > - *`core/security.py` (module mật mã & chống tấn công): ký và xác minh **HMAC-SHA256** cho mọi file `.npy` trong `data/embeddings/.manifest.json` (bảng chữ ký toàn vẹn). Khóa bí mật 32-byte không hardcode mà tự sinh ngẫu nhiên ở lần đầu, rồi mã hóa bằng **Windows DPAPI** tại `C:\ProgramData\BaymaxFaceID\template.key` + NTFS ACL (hoặc `0600` trên Linux). Sửa 1 byte hoặc dán lậu `.npy` sẽ bị từ chối nạp ngay. Đồng thời lớp `RateLimiter` khóa `45s` sau `3` lần sai (`< 1ms` không bật camera) và chặn DoS Flood (`5 req/s`).*
   > - *`core/server.py` và `platforms/linux/camera.py` (quản lý V4L2 Linux): kiểm tra **SHA-256** 3 model ONNX khớp `config/config.json`, xác thực tiến trình gọi IPC (`GetExtendedTcpTable` / `SO_PEERCRED`), chặn Virtual Camera (OBS, `v4l2loopback`) và bắt `CAMERA_BUSY`.*
   > - *Về pháp lý (**Nghị định 13/2023/NĐ-CP & GDPR Điều 9**): **Zero-Image Retention** (chỉ xử lý ảnh trên RAM), vector 512-D chiếu 1 chiều không thể giải mã ngược, 100% cục bộ không Cloud."*
2. **Code Walkthrough trực tiếp trên VS Code (~50 giây):**
   - **Tab 5 — [security.py](file:///C:/Users/ADMIN/faceid-auth-desktop/core/security.py):**
     - Dòng `27` (`class RateLimiter`): khóa 45s sau 3 lần sai + chặn Flood 5 req/s.
     - Dòng `155` (`_dpapi_protect`): gọi `CryptProtectData` bảo vệ khóa HMAC theo bảo mật hệ điều hành.
     - Dòng `331` (`sign_embedding_file`) & dòng `355` (`verify_embedding_file`): ký và kiểm định tính toàn vẹn template `.npy`.

---

#### FLOW 6: Quản Trị Modern GUI Offline, Audit Log & Kiểm Toán Hệ Thống (12:30 – 15:00)

1. **Ý nghĩa & Code Walkthrough `gui/modern_gui.py` (~45 giây):**
   > *"Để vận hành mượt ngay cả khi không có Internet, `gui/web/index.html` (giao diện Dashboard) dùng toàn bộ tài nguyên cục bộ trong `gui/web/assets/` (Tailwind CSS, Font Awesome, Plus Jakarta Sans) kết nối với `gui/modern_gui.py` (backend PyWebView + MJPEG local server). Mọi thay đổi cấu hình ghi vào `config/policy.json` và Hot-Reload sang Daemon; mọi sự kiện xác thực ghi vào `data/daemon/daemon.log` (nhật ký kiểm toán UTF-8) để giải quyết chữ R (Repudiation) trong STRIDE."*
   - **Tab 6 — [modern_gui.py](file:///C:/Users/ADMIN/faceid-auth-desktop/gui/modern_gui.py):**
     - Dòng `144` (`class FaceIDApi`): 27 phương thức cầu nối JS ↔ Python.
     - Dòng `373` (`save_settings`): lưu `config/policy.json` và gửi lệnh `reload` sang Daemon không cần restart máy.
     - Dòng `792` (`get_audit_events`): phân tích `data/daemon/daemon.log` thành bảng sự kiện có bộ lọc & phân trang (tách biệt với `get_logs()` thô cho Dev).
2. **Live Demo 3 — GUI Offline, `DEV_GUIDE.html`, Audit & Fuzzing (~75 giây):**
   - **Modern GUI:** Chỉ giao diện chạy mượt không cần Wi-Fi, bấm đổi 3 mức bảo mật (Hot-Reload), mở **Tab Nhật ký bảo mật** chỉ các sự kiện vừa phát sinh từ Demo 1 & 2 *(không bấm xóa log thật để giữ minh chứng)*.
   - **Bàn giao tài liệu Dev [DEV_GUIDE.html](file:///C:/Users/ADMIN/faceid-auth-desktop/docs/DEV_GUIDE.html):** Bấm Mục **`03`** (*Từ điển 100% File & Bản đồ Tác vụ Nhanh*), bấm lọc `Runtime cốt lõi` / `Build / Cài OS`, gõ `DPAPI` vào ô tìm kiếm và chỉ nút **In / Xuất PDF** (100% offline, khớp tuyệt đối với code).
   - **Terminal PowerShell:**
     ```powershell
     .\venv\Scripts\python.exe scripts\system_health_audit.py
     .\venv\Scripts\python.exe eval\fuzz_socket.py
     ```
     *Chỉ kết quả:* **`10/10 HẠNG MỤC ĐẠT CHUẨN HOÀN TOÀN`** (`system_health_audit.py` — kiểm toán toàn hệ thống) và **`PASS (6/6)`** (`eval/fuzz_socket.py` — chứng minh Daemon chống JSON hỏng, Path Traversal, Shell Injection, Payload 100KB, Binary rác và chặn 17/20 request DoS Flood không crash). *(Nhắc thêm `eval/benchmark.py`, `eval/metrics.py`, `eval/train_fusion.py`, `eval/roc_curve.png` phục vụ đánh giá hiệu năng và huấn luyện Fusion).*
3. **Kết luận (~15 giây):**
   > *"Về giới hạn, do dùng webcam RGB nên hệ thống phụ thuộc ánh sáng (`> 10 lux`) và là bài toán mở trước mặt nạ silicone 3D siêu thực — vì vậy luôn có cơ chế Fail-Closed về mật khẩu dự phòng. Nhóm xin cảm ơn thầy/cô và sẵn sàng trả lời câu hỏi!"*

---

## 3. Ngân Hàng 12 Câu Hỏi Phản Biện (Q&A Defense Bank)

### Nhóm câu hỏi cho Thành viên 1 (OS, DLL C++, Linux PAM, IPC)
1. **Tại sao trên Windows không viết màn hình khóa bằng Python mà phải viết C++ DLL?** → Vì `Win + L` chạy trên **Winlogon Secure Desktop** (`LogonUI.exe`) cô lập hoàn toàn, chỉ COM DLL chuẩn `ICredentialProvider` trong `System32` mới được phép hiển thị và gọi `AutoLogon` tới `lsass.exe`.
2. **Nếu Daemon chưa kịp chạy hoặc bị lỗi thì máy có bị khóa chết không?** → Không: `CSampleCredential.cpp` dùng TCP non-blocking timeout `400ms`, rớt kết nối sẽ trả về nhập mật khẩu ngay; Scheduled Task chạy ở `ONSTART` dưới quyền `SYSTEM` nên sẵn sàng trước màn hình đăng nhập.
3. **Trên Ubuntu, tại sao `systemd` hay lỗi không mở được camera hoặc GUI Polkit?** → Đã cấu hình tường minh `Group=video`, `PrivateDevices=false`, `DeviceAllow=char-video4linux rw` trong `faceid-auth.service`; trên GUI có `pkexec` kèm fallback nhập `sudo -S` trực tiếp.
4. **Làm sao phân biệt khi nào mở khóa nhanh (`Win + L`) và khi nào siết chặt (`Logon` / `sudo`)?** → `CSampleCredential.cpp` đọc `CREDENTIAL_PROVIDER_USAGE_SCENARIO` gửi `"windows-unlock"` hoặc `"windows-logon"`; Linux truyền tên dịch vụ PAM (`sudo`, `gdm-password`...); Daemon tra `config/policy.json`.

### Nhóm câu hỏi cho Thành viên 2 (AI Pipeline, Toán học, Khẩu trang, Liveness)
5. **Tại sao nén về 5 prototypes và dùng Top-2 (`0.70/0.30`) thay vì lấy `max` trên 30 mẫu?** → Tránh **FAR Inflation** ($1-(1-p)^N \approx N \cdot p$); Top-2 ép phải khớp ít nhất 2 góc gần nhau, kéo tụt điểm kẻ mạo danh.
6. **Chế độ khẩu trang có làm yếu bảo mật khi không đeo khẩu trang không?** → Không: nhánh khẩu trang là Opt-in, độ giảm `-0.05` (sàn `0.52 / 0.58`) chỉ kích hoạt khi khung hình thực tế đang đeo khẩu trang và đối chiếu trên `masked/*.npy`; mặt trần luôn giữ 100% ngưỡng gốc.
7. **Làm sao chống nhảy qua lại giữa 5 chấm vàng và 2 chấm mắt?** → Dùng kiểm tra kép 112×112 + bám 5 mốc (tránh lệch khi quay đầu, giới hạn trần dung sai tránh tóc mai) kết hợp `MaskStateSmoother` EMA (`α=0.35`) + Hysteresis (`vào ≥ 0.55`, `thoát ≤ 0.37`).
8. **Nếu đeo khẩu trang rồi quay nghiêng lúc đăng ký thì sao?** → `check_full_face_visible()` trong `enroll.py` bắt buộc đủ 5 mốc mắt–mũi–miệng đúng thứ tự, `det_conf ≥ 0.70`, chặn tức thì nếu `raw_mask_conf ≥ 0.42` và kiểm tra lại `best_frame` trước khi lưu.

### Nhóm câu hỏi cho Thành viên 3 (Bảo mật, DPAPI/HMAC, Pháp lý, Kiểm thử)
9. **Nếu kẻ xấu copy lậu file `.npy` vào `data/embeddings/` thì sao?** → Bị `verify_embedding_file()` chặn ngay vì không có chữ ký **HMAC-SHA256** khớp trong `.manifest.json`; khóa HMAC được bảo vệ bằng **Windows DPAPI** + NTFS ACL.
10. **Mật khẩu mở khóa trên Windows lưu ở đâu, có an toàn không?** → Được lưu trong **Windows LSA Secret (`L$FaceIDHybridWinPassword`)** qua `core/win_secret.py` (chỉ tiến trình `SYSTEM` như `LogonUI.exe` mới đọc được, không lưu plaintext trong Registry thường) và xóa sạch trên RAM bằng `SecureZeroMemory()`.
11. **Có vi phạm Nghị định 13/2023/NĐ-CP hay GDPR không?** → Không: Zero-Image Retention (không lưu ảnh xuống đĩa), vector 512-D không thể giải mã ngược, 100% cục bộ không Cloud, hỗ trợ xóa vĩnh viễn bất kỳ lúc nào.
12. **Tại sao `fusion_model.json` đạt `AUC = 1.0000`?** → Đây là kết quả kiểm định chéo 5-Fold trên tập 2,500 mẫu đa phương thức tách biệt rõ; trong môi trường thực tế đa dạng ánh sáng hơn, FAR/FRR có thể dao động nên hệ thống cung cấp 3 mức bảo mật để cân chỉnh.

---

## 4. Phương Án Dự Phòng Sự Cố (Plan B)

| Sự cố | Xử lý bình tĩnh trong 5 giây |
| :--- | :--- |
| **Phòng chiếu ngược sáng / quá tối** | Xoay nhẹ laptop tránh nguồn sáng sau lưng hoặc tăng độ sáng màn hình tối đa làm đèn phụ. |
| **Báo `CAMERA_BUSY` lúc bấm `Win + L`** | Nhập mật khẩu dự phòng → bấm **Tắt Camera** trong Tab Camera của GUI → tận dụng giải thích luôn cơ chế chống xung đột camera & Fail-Closed! |
| **Zoom/Meet làm đen màn hình `Win + L`** | Mở video 20s đã quay sẵn bằng điện thoại, sau đó quay lại demo live `enroll.py`, Tab Camera, `system_health_audit.py` và `fuzz_socket.py`. |
| **Lỡ sai 3 lần bị Lockout 45s** | Giải thích ngay cho thầy: *"Đây chính là cơ chế Anti-Brute-Force tự khóa 45s đang hoạt động!"* rồi mở Tab Audit Log chỉ dòng cảnh báo. |

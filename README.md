# Hệ thống Tự động hóa Chạy Ngầm Affiliate (Google Sheet + Drive + Google Flow)

Chỉ cần đăng nhập tài khoản **Gmail Pro** của bạn trên cửa sổ Chrome **1 lần duy nhất** — từ sau mỗi khi **bật máy tính Windows**, hệ thống tự động chạy ngầm hoàn toàn (không bật cửa sổ CMD đen, Chrome chạy thu nhỏ):

1. Tải trực tiếp bảng `Quan_Ly_Affiliate` (giữ nguyên toàn bộ Smart Chip dẫn tới thư mục Drive `Mẫu hình`, `Input`, `Output` — **không cần tạo `credentials.json`**).
2. Lọc các dòng đang ở trạng thái **`Chờ làm`** và có đủ thông tin sản phẩm.
3. Phân tích cột **`NOTE`** để lấy danh sách màu (`mơ, xám, nâu`, `đen, trắng`, ...) và yêu cầu phối đồ (`phối với áo/quần của mình`).
4. Tải ảnh sản phẩm + ảnh mẫu từ Google Drive, chuẩn hóa `.jpg` và phân loại đúng ảnh cho từng màu (tự bỏ qua ảnh banner/bảng màu).
5. Chạy trên **Google Flow** (tài khoản Pro đã lưu sẵn):
   - **Tạo ảnh** bằng `Nano Banana 2.1` (`9:16`, `x1`) — có **chốt bảo vệ `0 tín dụng`** (chỉ tạo ảnh khi miễn phí credit).
   - **Tạo video** bằng `Veo 3.1 - Lite` (hoặc `Omni 1.2 Flash`) từ ảnh ghép đơn đẹp nhất — có giới hạn tín dụng tối đa/lượt chạy.
6. Upload toàn bộ ảnh & video kết quả lên **`OUTPUT/<Tên màu>/`** trên Google Drive (tự tạo `OUTPUT/` nếu mã đó chưa có).
7. Cập nhật cột **`Trạng thái AI`** trên Google Sheet sang **`Đã xong`** (và tự điền ngày vào cột `NGÀY`).
8. Lưu checkpoint sau từng file trong `work/state.json` — tắt máy giữa chừng bật lại vẫn chạy tiếp đúng phần chưa xong, **không tạo trùng và không mất thêm tín dụng**.

---

## Cách sử dụng cực gọn

- **`1_CAI_DAT.bat`**: Cài môi trường `.venv` và mở Chrome để đăng nhập lại Gmail Pro (khi cần đổi tài khoản hoặc hết phiên).
- **`2B_CHAY_THU_AFF1.bat`**: Chạy thử riêng mã **`AFF_1`** để kiểm tra trước.
- **`2_CHAY_NGAY.bat`**: Chạy ngay lập tức tất cả các dòng đang `Chờ làm`.
- **`3_BAT_TU_DONG_KHI_MO_MAY.bat`**: Bật chế độ **tự chạy ngầm khi mở máy Windows** (qua `scripts/launch_silent.vbs`).
- **`4_TAT_TU_DONG.bat`**: Tắt chế độ tự chạy khi mở máy.

> **Lưu ý quyền chia sẻ**: Tài khoản Gmail Pro bạn đăng nhập trong Chrome cần có quyền **Xem/Sửa** đối với Google Sheet `Quan_Ly_Affiliate` và thư mục Google Drive chứa các mã `AFF_*` (nếu Sheet/Drive đang bật *"Bất kỳ ai có đường liên kết đều có quyền Chỉnh sửa"* thì hoạt động ngay lập tức).

---

## Tùy chỉnh nhanh trong `config.yaml`

- `generation.images_per_color`: số ảnh/màu (mặc định `3`).
- `generation.videos_per_color`: số video/màu (mặc định `1`).
- `generation.output_layout`: `by_color` (`OUTPUT/Mo/`, `OUTPUT/Xam/`, `OUTPUT/Nau/`), `by_type`, hoặc `flat`.
- `flow.image.require_zero_credit`: `true` (bảo vệ không tốn credit cho ảnh).
- `flow.video.model`: `"Veo 3.1 - Lite"` hoặc `"Omni 1.2 Flash"`.
- `flow.video.max_credits_per_run`: giới hạn tín dụng video tối đa mỗi lượt chạy (mặc định `240`).
- `daemon.poll_interval_minutes`: tự kiểm tra Sheet mới mỗi `30` phút khi chạy ngầm.
- *(Tùy chọn)* Thêm `GEMINI_API_KEY` vào `.env` để dùng Gemini Vision phân loại màu sản phẩm.
- *(Tùy chọn nâng cao)* Nếu sau này bạn đặt thêm `credentials.json` (Google Cloud OAuth) vào `d:\Affi\`, hệ thống sẽ tự động chuyển sang Google Sheets/Drive API chính thức (`workspace_mode: "auto"`).

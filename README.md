# Antigravity Telegram Remote (Pha 1)

Điều khiển **Google Antigravity 2.0 Desktop App** đang chạy trên laptop Windows trực tiếp từ điện thoại qua **Telegram Bot** (sử dụng Chrome DevTools Protocol chỉ lắng nghe trên `127.0.0.1`).

## Tính năng hiện có (Pha 1 — MVP + Calibrator)

- **Gửi prompt & nhận kết quả trọn vẹn**: Nhắn tin trực tiếp trong DM 1-1 với bot để gửi vào khung chat Antigravity 2.0 đang mở. Tự động tách tin nhắn dài (>4096 ký tự, giữ nguyên code block) hoặc gửi file `response.md` nếu rất dài.
- **1 tin nhắn trạng thái live**: Cập nhật tiến độ mỗi 3–5 giây kèm nút inline `🛑 Dừng` và `📸 Xem màn hình`.
- **Duyệt quyền tương tác (Approval Watcher)**: Tự động theo dõi hộp thoại xác nhận (`Allow / Reject / Proceed...`) ngay cả với tác vụ bạn mở sẵn trên laptop trước khi rời đi, chụp ảnh hộp thoại và đẩy nút bấm duyệt lên Telegram.
- **An toàn mặc định (Fail-closed)**:
  - Chặn mọi Telegram User ID không có trong `ALLOWED_USER_IDS`.
  - Chỉ cho phép kết nối CDP trên loopback (`127.0.0.1` / `localhost`).
- **Launcher 1-click Windows (`start_remote.bat`)**: Tự mở/kết nối Antigravity với CDP localhost, tự kích hoạt Win32 `SetThreadExecutionState` chống Sleep (vẫn cho phép khóa màn hình `Win+L`).
- **Công cụ tự soi DOM (`inspect`)**: Kiểm tra độ khớp của `selectors.json` với phiên bản Antigravity 2.0 thực tế trên máy bạn và xuất báo cáo JSON + ảnh chụp màn hình.

## Thiết lập nhanh (3 phút)

### Bước 1: Tạo Bot Telegram & lấy User ID
1. Nhắn [@BotFather](https://t.me/BotFather) lệnh `/newbot` để lấy **Bot Token**.
2. Nhắn [@userinfobot](https://t.me/userinfobot) để lấy **User ID** dạng số của riêng bạn.
3. Mở khung chat với bot vừa tạo và bấm **Start** (`/start`).

### Bước 2: Cấu hình `.env`
```powershell
Copy-Item .env.example .env
```
Điền ít nhất 2 dòng bắt buộc trong `.env`:
```env
TELEGRAM_BOT_TOKEN=123456:ABC...
ALLOWED_USER_IDS=987654321
```

### Bước 3: Kiểm tra & hiệu chỉnh DOM selector (lần đầu tiên)
Chạy lệnh sau để mở Antigravity ở chế độ CDP và tự soi DOM:
```powershell
.\start_remote.ps1 -Inspect
```
Kết quả sẽ được lưu tại `_inspect_output/dom_report.json` và `_inspect_output/window.png`. Nếu mục nào báo `[MISS]`, cập nhật selector tương ứng trong `selectors.json`.

### Bước 4: Khởi chạy 1-click trước khi rời laptop
Nhấp đúp **`start_remote.bat`** (hoặc chạy `.\start_remote.ps1`). Sau khi bot chạy ổn định, bạn có thể nhấn **`Win + L`** để khóa màn hình laptop an toàn rồi điều khiển từ điện thoại.

## Lệnh Telegram hỗ trợ (Chặng 1 — Lõi đã xác minh DOM thật)
- Nhắn văn bản bất kỳ: Gửi prompt vào cuộc hội thoại đang mở (tự xóa tin trạng thái `[RUN]` khi trả lời xong)
- `/menu`: Bảng điều khiển nhanh dạng nút inline
- `/status`: Xem tình trạng CDP & trạng thái Agent
- `/shot`: Chụp ảnh màn hình cửa sổ Antigravity
- `/stop`: Dừng tác vụ đang chạy
- `/new`: Tạo cuộc hội thoại mới
- `/inspect`: Kiểm tra nhanh độ khớp DOM selector
- `/dump [tên]`: Chụp DOM thật (HTML + ảnh) lưu vào `_inspect_output/` để hiệu chỉnh các chặng tiếp theo

Xem kiến trúc chi tiết, quy chuẩn UI/UX và lộ trình 5 chặng tại [DESIGN.md](DESIGN.md).

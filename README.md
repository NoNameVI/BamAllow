# TELEGRAVITY — Điều khiển Antigravity Desktop từ xa qua Telegram

Một công cụ cầu nối (remote bridge) kết nối **Google Antigravity 2.0 Desktop** trên Windows với **Telegram Bot** thông qua Chrome DevTools Protocol (CDP) nội bộ (`127.0.0.1:9222`).

Bạn có thể khóa màn hình laptop (`Win + L`), đi pha cà phê, nằm trên giường hoặc ra ngoài mà vẫn:
- Gửi prompt, đọc câu trả lời dài (tự tách tin hoặc xuất `response.md`), chụp ảnh màn hình (`/shot`).
- Nhận thông báo và **bấm duyệt quyền / trả lời câu hỏi của Agent (`[CONFIRM]`)** ngay trên điện thoại.
- Chuyển Project (`/projects`), chuyển đúng đoạn chat (`/chats`).
- Đổi Model và Thinking Effort ngay trên Telegram.

---

## Hỏi đáp nhanh (Đọc cho đỡ bỡ ngỡ)

### 1. Đây là gì?
- Đây là một dự án kết nối và điều khiển **Antigravity Desktop** thông qua **Telegram Bot** (chạy Long Polling từ máy bạn, không cần mở port router hay thuê server).

### 2. Cái này có an toàn không?
- Có... tôi nghĩ vậy.
- Nói nghiêm túc thì:
  - CDP chỉ mở trên `127.0.0.1` (loopback nội bộ), chặn IP ngoài.
  - Bot khóa cứng theo `ALLOWED_USER_IDS` (chỉ đúng Telegram User ID số của bạn mới nhắn được).
  - **Không** có lệnh nâng quyền Agent (`/perm`) hay đọc/tải file bừa bãi từ xa để giữ ranh giới an toàn.
  - *Lưu ý:* Telegram Bot API không mã hóa đầu-cuối (E2EE), nên đừng nhắn mật khẩu hay API key qua chat. Nếu vẫn thấy hồi hộp, hãy backup dữ liệu của bạn vào một thư mục mới, trong một phân vùng ổ đĩa an toàn, nằm trong một ổ cứng mới, của một thiết bị mới mà bạn nhất định phải mua để đảm bảo an toàn tuyệt đối khi cài bộ này :))).

### 3. Tại sao tôi phải cần cài cái này?
- Vì các giải pháp remote khác quá phức tạp với bạn... hoặc đơn giản là bạn lỡ tay copy lệnh cài đặt, lỡ tay mở PowerShell, lỡ tay dán lệnh vào và cuối cùng lỡ tay nhấn `Enter`.
- Hoặc thực tế hơn: bạn muốn vừa đi ra ngoài vừa bấm **Allow** cho Agent chạy tiếp thay vì ngồi nhìn màn hình chờ nó hỏi.

---

## Hỗ trợ hệ điều hành

- **Windows:** Hỗ trợ đầy đủ (`start_remote.ps1` / `start_remote.bat`).
- **macOS / Linux:** Thỉnh thoảng sẽ cập nhật khi còn token.

---

## Cài đặt trong 3 bước (Windows)

### Bước 1: Chuẩn bị Telegram Bot
1. Nhắn `@BotFather` trên Telegram → gõ `/newbot` → lấy `TELEGRAM_BOT_TOKEN`.
2. Nhắn `@userinfobot` → lấy **User ID** dạng số (ví dụ `123456789`).

### Bước 2: Tải repo & cấu hình `.env`
```powershell
git clone https://github.com/NoNameVI/TELEGRAVITY.git
cd TELEGRAVITY
Copy-Item .env.example .env
```
Mở file `.env` và điền ít nhất 2 dòng:
```env
TELEGRAM_BOT_TOKEN=token_cua_ban
ALLOWED_USER_IDS=123456789
```

### Bước 3: Chạy
Mở PowerShell tại thư mục dự án (hoặc double-click `start_remote.bat`):
```powershell
.\start_remote.ps1
```
Script sẽ tự tìm `Antigravity.exe`, mở kèm CDP localhost (`127.0.0.1:9222`), cài dependency qua `uv` và khởi động bot.

---

## Danh sách lệnh trên Telegram

- Nhắn văn bản bất kỳ: Gửi prompt vào đoạn chat đang mở trên Antigravity.
- `/menu`: Bảng điều khiển nhanh (nút bấm inline).
- `/projects`: Xem & chọn Project trên sidebar.
- `/chats [all]`: Xem & chuyển đúng cuộc hội thoại.
- `/model`: Đổi Model và mức Thinking Effort.
- `/effort`: Đổi nhanh mức Thinking Effort của model hiện tại.
- `/status`: Xem trạng thái kết nối CDP & Agent.
- `/shot`: Chụp ảnh màn hình Antigravity.
- `/stop`: Dừng tác vụ đang chạy.
- `/new`: Tạo cuộc hội thoại mới.
- `/inspect` / `/dump [tên]`: Soi & chụp DOM thật phục vụ debug.

---

## Giấy phép

MIT License — xem chi tiết tại [LICENSE](./LICENSE).

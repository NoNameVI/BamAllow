# BamAllow - Bấm Allow cho Agent từ trên giường qua Telegram

![Python](https://img.shields.io/badge/Python-3.12%2B-blue?style=flat-square) ![Platform](https://img.shields.io/badge/Platform-Windows-brightgreen?style=flat-square) [![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](./LICENSE) [![VibeCode](https://img.shields.io/badge/VibeCode-detected-ff69b4?style=flat-square)](./docs/VIBECODE.md)

Languages: **Tiếng Việt** · [English](./docs/README.en.md)

Lô anh em. Đây là repo cầu nối điều khiển **Google Antigravity 2.0 Desktop** trên Windows thông qua **Telegram Bot**, chạy bằng Chrome DevTools Protocol ngay trên `127.0.0.1:9222`.

Nói thẳng cho dễ hình dung: anh em cứ khóa màn hình laptop bằng `Win + L`, đi pha cà phê, nằm dài trên giường hay ra ngoài hít khí trời, còn mọi thứ trên Antigravity vẫn nằm gọn trong điện thoại. Từ gửi prompt, đọc câu trả lời dài, chụp ảnh màn hình, chuyển Project, nhảy sang đúng đoạn chat, đổi Model và Thinking Effort, cho tới cái quan trọng nhất: **nhận thông báo và bấm duyệt quyền cho Agent chạy tiếp** mà không phải lết về bàn phím.

---

## Hỏi nhanh đáp gọn

### 1. Đây là cái gì?
Đây là cầu nối điều khiển Antigravity Desktop qua Telegram Bot. Máy bạn chủ động gọi ra Telegram bằng Long Polling, không cần mở port router, không cần thuê VPS, cũng không cần cài thêm dịch vụ trung gian bên ngoài nào cả.

### 2. Cái này có an toàn không?
Có... tôi nghĩ vậy.

Nói nghiêm túc thì hệ thống đã khóa mấy chỗ quan trọng nhất:
- CDP chỉ lắng nghe nội bộ trên `127.0.0.1`, chặn thẳng mọi cấu hình IP bên ngoài.
- Bot khóa cứng theo danh sách `ALLOWED_USER_IDS` dạng số, người lạ nhắn vào bị chặn im lặng từ vòng gửi xe.
- Không làm tính năng nâng quyền Agent từ xa hay đọc và tải file linh tinh về điện thoại, giữ đúng ranh giới để bạn chỉ duyệt quyền chứ không tự phá rào.

Nhưng thành thực mà nói, Telegram Bot API không mã hóa đầu-cuối, nên anh em đừng có dại nhắn mật khẩu hay API key vào đây. Còn nếu vẫn thấy tim đập thình thịch, hãy backup toàn bộ dữ liệu của bạn vào một thư mục mới, nằm trong một phân vùng ổ đĩa an toàn, trên một ổ cứng mới, của một thiết bị mới mà bạn nhất định phải mua để đảm bảo an toàn tuyệt đối khi cài bộ này :))).

### 3. Tại sao tôi phải cần cài cái này?
Vì các giải pháp remote khác quá phức tạp với bạn... hoặc đơn giản là bạn lỡ tay copy lệnh cài đặt, lỡ tay mở PowerShell, lỡ tay dán vào và cuối cùng lỡ tay nhấn Enter.

Hoặc thực tế hơn: đời còn đầy việc phải làm, hơi đâu mà ngồi dán mắt vào màn hình chờ Agent hỏi một câu xin phép chạy lệnh rồi mới bấm Allow.

Đúng vậy! Bạn có thể vibecode ra plugin này chỉ với 1 prompt, nhưng cần gì phải tốn token khi đã có tôi tốn token thay bạn :).

---

## Hệ điều hành hỗ trợ

- **Windows:** Chạy ngon lành qua `start_remote.ps1` hoặc double-click `start_remote.bat`.
- **macOS và Linux:** Thỉnh thoảng sẽ cập nhật khi còn token.

---

## Cài đặt 1 chạm

Sao chép prompt bên dưới và dán cho thằng đệ Phi Trọng Lực của bạn:

```text
Hãy giúp tôi cài đặt plugin BamAllow vào app hiện tại nhé. Link repo github: https://github.com/NoNameVI/BamAllow
```

Hoặc tự cài thủ công trong 2 bước bên dưới:

### Bước 1: Lấy Token và User ID
1. Nhắn `@BotFather` trên Telegram, gõ `/newbot` để lấy `TELEGRAM_BOT_TOKEN`.
2. Nhắn `@userinfobot` để lấy **User ID** dạng số, ví dụ `123456789`.

### Bước 2: Clone về và chạy luôn
```powershell
git clone https://github.com/NoNameVI/BamAllow.git
cd BamAllow
.\start_remote.bat
```
Anh em cũng có thể double-click thẳng file `start_remote.bat` thay cho PowerShell để không bị Windows chặn quyền chạy script.

Lần đầu chạy:
- Nếu máy chưa có `uv`, script sẽ hỏi xác nhận để tự cài `uv` và tự tải môi trường Python luôn.
- Nếu chưa có file `.env`, script tự bật trình thiết lập nhanh `agy-remote setup` hỏi Token, User ID và `CDP_PORT`, tự ghi `.env`, **tự cài luôn plugin BamAllow**, mở Antigravity kèm CDP nội bộ và chạy bot.

Lưu ý nhỏ về cổng `CDP_PORT`: mặc định là `9222`, hợp lệ từ `1024` đến `65535`. Nếu máy bạn đang có Chrome debug, Playwright hoặc server nào khác chiếm sẵn cổng `9222` trên `127.0.0.1`, cứ đổi sang một cổng khác để khỏi đụng hàng. Sau này muốn đổi lại Token, User ID hay cổng thì chạy:

```powershell
uv run agy-remote setup
```

---

## Nút gạt ON / OFF ngay trong Antigravity

Khi bạn chạy `.\start_remote.ps1` lần đầu hoặc `uv run agy-remote setup`, trình thiết lập sẽ **tự cài luôn plugin BamAllow** vào Antigravity mà không cần chép file hay sửa JSON bằng tay. Bạn chỉ cần mở mục **Plugins** trong Antigravity để bật **BamAllow**, sau đó bấm vào mục **BamAllow** ở sidebar trái.

- **Bấm ON:** Tự đóng và mở lại Antigravity kèm cổng CDP, đồng thời chạy ngầm Bot Telegram.
- **Bấm OFF:** Diệt sạch cây tiến trình Bot và mở lại Antigravity bản sạch không mở cổng.
- **Mở bằng shortcut Desktop bình thường:** Cổng CDP vẫn tắt như mặc định, không bị sửa shortcut.
- **Chống đụng cổng:** Nếu cổng `CDP_PORT` đang bị app khác chiếm trên `127.0.0.1`, giao diện tự báo bận và chặn thao tác thay vì nhận nhầm ON.

![BamAllow trên sidebar Antigravity](./docs/assets/sidebar-plugin.png) ![Giao diện nút gạt ON/OFF BamAllow](./docs/assets/toggle-switch.jpg)

---

## Các lệnh trên Telegram

- **Nhắn chữ bất kỳ:** Gửi prompt thẳng vào đoạn chat đang mở trên Antigravity.
- `/menu` - Mở bảng nút bấm điều khiển nhanh.
- `/projects` - Xem và chọn Project trên sidebar.
- `/chats` - Xem và chuyển sang đúng đoạn chat, thêm `all` để xem toàn bộ.
- `/model` - Đổi Model và mức Thinking Effort.
- `/effort` - Đổi nhanh mức Thinking Effort của model hiện tại.
- `/status` - Kiểm tra trạng thái CDP và Agent.
- `/shot` - Chụp ảnh màn hình Antigravity gửi về điện thoại.
- `/stop` - Dừng tác vụ đang chạy.
- `/new` - Mở một cuộc hội thoại mới.
- `/inspect` và `/dump` - Soi và chụp DOM thật ra máy khi cần debug.

---

## Gỡ cài đặt 1 chạm

Nếu một ngày đẹp trời bạn quyết định tự đi bộ về bàn phím bấm Allow cho khỏe người, đừng chỉ xóa mỗi trong trang **Plugins** của Antigravity vì cách đó không tắt Bot chạy ngầm và còn bỏ lại `.env`, `.venv`, file log.

Double-click thẳng [uninstall.bat](./uninstall.bat) (hoặc chạy trong PowerShell tại thư mục repo):

```powershell
.\uninstall.bat
```

Script sẽ hỏi xác nhận rồi lo từ A đến Z: dừng Bot Telegram và tiến trình MCP, gỡ plugin trong `%USERPROFILE%\.gemini\config\plugins\bamallow` (dọn luôn `telegravity` cũ nếu rỗng), xóa `.env`, log, `_remote_uploads`, `_inspect_output` và `.venv`. Nó cũng hỏi thêm bạn có muốn tự khởi động lại Antigravity để xóa sạch **BamAllow** khỏi giao diện luôn không.

Nếu chỉ muốn gỡ bằng CLI hoặc giữ lại file `.env` để hôm nào lười lại cài tiếp:

```powershell
uv run --no-sync agy-remote uninstall --keep-env
```

Hỗ trợ thêm cờ `-y` (bỏ qua hỏi xác nhận) và `--restart-clean` (khởi động lại Antigravity không mở cổng CDP). Xong xuôi, thư mục mã nguồn repo vẫn được giữ nguyên - muốn bay màu luôn thì xóa tay thư mục `BamAllow` là sạch bóng.

---

## Giấy phép

MIT License - xem chi tiết tại [LICENSE](./LICENSE).

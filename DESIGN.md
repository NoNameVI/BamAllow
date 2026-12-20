# DESIGN.md — Antigravity Telegram Remote

> **Trạng thái tài liệu:** Bản thiết kế chuẩn (Single Source of Truth) — đã chốt qua `/grill-me`.
> **Nguyên tắc tối thượng:** Làm hoạt động chắc chắn từng chức năng cơ bản rồi mới xây dựng dần lên. **Tuyệt đối không tự ý đoán DOM selector, không tự ý viết code theo đường tắt.**

---

## 1. Mục tiêu & Nguyên tắc Thiết kế

**Mục tiêu:** Điều khiển ứng dụng **Google Antigravity 2.0 Desktop (Electron trên Windows)** từ xa qua **Telegram Bot (DM 1-1)** thông qua Chrome DevTools Protocol (CDP) chỉ mở trên loopback `127.0.0.1`, hoạt động ổn định cả khi laptop đã khóa màn hình (`Win + L`).

### 8 Nguyên tắc cốt lõi (Bắt buộc tuân thủ)

1. **Evidence-First (Có DOM thật mới viết code):**
   - Không viết bất kỳ CSS selector hay luồng tương tác UI nào nếu chưa có file dump JSON thật trong `_inspect_output/<tên>.json` (chụp qua `/dump <tên>`) chứng minh phần tử đó tồn tại ở đúng trạng thái UI mục tiêu.
2. **Xóa sạch code chưa kiểm chứng — xây tăng tiến theo từng Chặng:**
   - Chỉ giữ trong codebase những tính năng đã có bằng chứng DOM thật.
   - Toàn bộ code suy đoán của các chặng chưa nghiệm thu (Chặng 2–5) sẽ được dọn sạch khi tái cấu trúc nền tảng, và chỉ code mới từng chặng sau khi có `/dump` thật và chặng trước đạt **OK** trên Telegram.
3. **Stateless (Antigravity là nguồn sự thật duy nhất):**
   - Bot không lưu database hay file lịch sử. Mọi trạng thái (cuộc hội thoại đang mở, project, model, hộp thoại duyệt quyền, ô nháp) đều đọc trực tiếp từ DOM sống của Antigravity — đảm bảo luôn khớp khi người dùng thao tác song song trên laptop.
   - RAM chỉ giữ bộ nhớ đệm ngắn hạn cho token `callback_data` (giới hạn `< 64 bytes` của Telegram) và fingerprint của hộp thoại duyệt đang hiển thị.
4. **Native Input Events mặc định:**
   - Ưu tiên sự kiện chuột/phím thật của Chromium qua CDP (`Input.dispatchMouseEvent`: `click_at`, `hover_at`; `Input.dispatchKeyEvent`: `insert_text`, `press_enter`, `press_escape`, `clear_focused_input`) thay vì gọi giả lập `el.click()` hay gán `innerText`, vì Antigravity 2.0 dùng React + Lexical + Base UI.
5. **Post-Action Verification (Cấm báo thành công ảo):**
   - Mọi thao tác làm thay đổi trạng thái UI (duyệt quyền, chuyển chat, đổi model/effort, đính kèm/gỡ file) **bắt buộc phải đọc lại DOM sau khi thực hiện** để kiểm chứng thay đổi thực sự xảy ra trước khi trả lời `[OK]` trên Telegram. Nếu trạng thái không đổi → báo `[WARN]` rõ ràng kèm gợi ý `/shot` hoặc `/dump`.
6. **Tuyệt đối không viết 1 dòng comment nào vào code:**
   - Không dùng `#`, `//`, `/* ... */` hay docstring chú thích trong bất kỳ file mã nguồn nào (Python, JS nhúng, test). Code phải tự rõ nghĩa nhờ đặt tên module, class, hàm, biến chuẩn xác.
7. **Tận dụng tối đa code cũ đã chắc chắn:**
   - Khi tái cấu trúc sang `driver/` và `handlers/`, tái sử dụng trực tiếp các thành phần đã chạy ổn định và kiểm chứng (`cdp.py`, `config.py`, `power.py`, `formatting.py`, `calibrator.py`, luồng gửi/nhận prompt, logic duyệt quyền `ask-question-option` + `interaction-continue-button`), không viết lại từ đầu những gì đã vững.
8. **Viết test trước, code sau (TDD):**
   - Trước khi viết code triển khai hoặc sửa lỗi trong `src/`, bắt buộc viết unit test trong `tests/` trước (chạy `uv run pytest -v` xác nhận fail), sau đó mới viết code tối thiểu để test pass 100%.

---

## 2. Kiến trúc Hệ thống & Cấu trúc Module

### Sơ đồ phân tầng

```mermaid
flowchart TD
    TG["Telegram App (Điện thoại)"] <-->|Bot API / Long Polling| APP["bot.py (RemoteBotApp + AllowlistMiddleware)"]
    APP --> H["handlers/ (Tách theo miền chức năng)"]
    H --> FMT["formatting.py (Tách tin & HTML an toàn)"]
    H --> DRV["driver/ (Tách theo miền UI + dom_helpers.py)"]
    H --> CAL["calibrator.py (/inspect & /dump DOM thật)"]
    H -.->|Chặng 5| WS["workspace.py (Local FS & Git read-only)"]
    DRV --> CDP["cdp.py (AsyncCDPClient — WS, Mouse, Key, Event)"]
    CDP <-->|127.0.0.1:9222| AGY["Antigravity 2.0 Desktop (Electron)"]
    APP --> PWR["power.py (Win32 AwakeGuard chống Sleep)"]
```

### Cấu trúc thư mục mục tiêu (Mỗi file gọn ~150–350 dòng)

> Các file đánh dấu `[Chặng 1]` tồn tại ngay sau đợt tái cấu trúc nền tảng. Các file `[Chặng 2..5]` **chỉ được tạo** khi bước vào đúng chặng tương ứng và đã có `/dump` thật.

```text
src/agy_remote/
├── __init__.py                 # [Chặng 1] Package init
├── __main__.py                 # [Chặng 1] CLI: run, doctor, inspect
├── config.py                   # [Chặng 1] Settings (.env) & SelectorConfig (selectors.json)
├── power.py                    # [Chặng 1] Win32 SetThreadExecutionState (chống Sleep, giữ Win+L)
├── formatting.py               # [Chặng 1] Tách tin nhắn giữ code block & format HTML Telegram
├── cdp.py                      # [Chặng 1] Async CDP WebSocket client (click_at, hover_at, keys, events, files)
├── calibrator.py               # [Chặng 1] inspect_dom() & dump_live_dom() (/dump <tên>)
├── bot.py                      # [Chặng 1] RemoteBotApp bootstrap, AllowlistMiddleware, lock & watcher loop
├── driver/
│   ├── __init__.py             # [Chặng 1] Export models & façade AntigravityDriver
│   ├── models.py               # [Chặng 1] Dataclasses dùng chung (UIState, ApprovalPrompt, ...)
│   ├── dom_helpers.py          # [Chặng 1] Shared JS helpers (isVisible, cleanText, btnLabel, coordsOf, makeClip)
│   ├── chat.py                 # [Chặng 1] get_state, send_prompt, stop_generation, start_new_chat, screenshot
│   ├── approval.py             # [Chặng 1] Phát hiện & bấm duyệt hộp thoại Confirm / Ask-Question
│   ├── navigation.py           # [Chặng 2] Projects & Conversations (chỉ tạo sau /dump sidebar)
│   ├── model.py                # [Chặng 3] Hover Model & Effort (gồm Extra-High, sau /dump model)
│   └── draft.py                # [Chặng 4] Attach file, danh sách chip & gỡ đính kèm / clear draft (sau /dump attachment)
├── handlers/
│   ├── __init__.py             # [Chặng 1] Đăng ký router theo chặng
│   ├── core.py                 # [Chặng 1] /start, /help, /status, /shot, /stop, /new, /inspect, /dump, on_prompt
│   ├── approval.py             # [Chặng 1] Approval watcher notification & cb_approve
│   ├── navigation.py           # [Chặng 2] /projects, /chats (+ sau đó /history, /rename, /undo ở Chặng 5)
│   ├── model.py                # [Chặng 3] /model, /effort
│   ├── draft.py                # [Chặng 4] on_attachment, MediaGroup album, /draft, /clear
│   └── workspace.py            # [Chặng 5] /files (chỉ tên file), /diff (git)
└── workspace.py                # [Chặng 5] Safe Local FS listing & Git CLI reader (không đọc/tải nội dung file)
```

---

## 3. Hợp đồng Kỹ thuật Lớp CDP & DOM (CDP Contract)

### 3.1. Lớp truyền tải `cdp.py` (`CDPTransport` Protocol)
Mọi giao tiếp với Electron đều đi qua Protocol `CDPTransport` để dễ mock trong `pytest`:
- **Kết nối & Tự phục hồi:** Tự động lọc bỏ `devtools://` và trang splash `data:text/html`, ưu tiên target khớp `CDP_TARGET_FILTER=Antigravity`. Khi WebSocket đứt (Antigravity reload), tự động reconnect và retry 1 lần.
- **Tương tác gốc (Native Input):**
  - `eval_js(expression)` — đọc DOM / tọa độ phần tử (tuyệt đối không lạm dụng để giả lập click phức tạp).
  - `click_at(x, y)` — `mouseMoved` → `mousePressed` → `mouseReleased` nút trái.
  - `hover_at(x, y)` — nhích con trỏ nhẹ rồi di vào `(x, y)` để kích hoạt `pointerenter`/`mouseenter`/`:hover`.
  - `insert_text(text)`, `press_enter()`, `press_escape()`, `clear_focused_input()` (`Ctrl+A` + `Backspace`).
  - `screenshot_png(clip=...)` — chụp toàn cửa sổ hoặc cắt đúng vùng card.
  - `set_intercept_file_chooser(enabled)`, `wait_for_event(method, timeout)`, `set_file_input_files(...)`.

### 3.2. Helper JS dùng chung (`driver/dom_helpers.py`)
Mọi đoạn JS trong `driver/*.py` nhúng chung 1 block helper chuẩn, tránh copy-paste rời rạc:
- `isVisible(el)`: kiểm tra `display !== 'none'`, `visibility !== 'hidden'`, `opacity !== 0`, `rect.width > 1 && rect.height > 1`.
- `cleanText(el)`: chuẩn hóa `(el.innerText || el.textContent || '').trim()`.
- `btnLabel(el)`: loại bỏ thẻ `<kbd>` / gợi ý phím tắt (`Ctrl+...`, `↵`) trước khi lấy nhãn nút.
- `coordsOf(el)`: `scrollIntoView({ block: 'center' })` rồi trả `{ x, y }` tâm phần tử.
- `makeClip(rect, pad)`: kẹp khung chụp ảnh an toàn trong viewport `(0..innerWidth, 0..innerHeight)`.

### 3.3. Bảng Bằng chứng DOM đã xác minh (Antigravity v2.38.0)

| Thành phần UI | Selector thật đã xác minh | Nguồn bằng chứng | Trạng thái |
| :--- | :--- | :--- | :--- |
| Ô nhập chat (Lexical) | `div[contenteditable='true'][aria-label='Message input']` | `dom_report.json`, `confirm.json` | ✅ Đã xác minh |
| Nút gửi prompt | `button[data-testid='send-button']` | `dom_report.json` | ✅ Đã xác minh |
| Nút dừng khi đang chạy | `button[data-testid='input-cancel-button']` | `confirm.json`, `mcptool.json` | ✅ Đã xác minh |
| Nút tạo chat mới | `button[data-testid='app-icon-new-conversation-button']` | `dom_report.json` | ✅ Đã xác minh |
| Phản hồi của Agent | `[data-testid='agent-response']` + `[data-testid='planner-response-text']` | `dom_report.json` | ✅ Đã xác minh |
| Thẻ xin phép / Trắc nghiệm | `label[data-testid='ask-question-option']` (`data-option-id`, `[data-testid='ask-question-option-text']`) + `button[data-testid='interaction-continue-button']` + `button[data-testid='interaction-skip-button']`, bọc trong khung viền ngoài cao hơn `[role='radiogroup']` 2–3 cấp `<div>` | `confirm.json`, `confirm.png`, `snapshot.json`, `mcptool.json` | ✅ Đã nghiệm thu (Chặng 1 OK) |
| Sidebar Project / Chat | `[data-testid='conversation-list-sidebar']` (virtualized list, sort theo `rect.top`), `[data-testid='section-header']` (`data-section-id='standalone'`), `button[data-testid='project-header']`, `[data-testid='conversation-row-sidebar']` (`data-cascade-id`, `data-selected`, con `a[href='/c/<id>']`) | `dom_report.json`, `confirm.json` | ✅ Đã nghiệm thu (Chặng 2 OK) |
| Popup Hover Model & Effort | `button[data-testid='model-selector-trigger']` (`data-model-label`), `div[data-testid='model-selector-panel']`, dòng có Effort `[role='menuitem'][data-testid='model-selector-effort-group-row'][data-model-base]`, Orchestrator `[data-testid='model-selector-orchestrator']` (`[data-testid='model-selector-orchestrator-model']`) mở submenu 2 tầng `[data-testid='orchestrator-picker-row'][data-model-base]` -> `[role='menuitemradio']`, submenu Effort `[role='menu'] [role='menuitemradio']` (`Low`, `Medium`, `High`, `Extra High`, `aria-checked`) | `model.json`, `model.png`, `Orchestrator.json`, `Orchestrator.png` | ✅ Đã nghiệm thu (Chặng 3 OK) |
| Chip Đính kèm & Nút gỡ | `input[type='file']` bên cạnh `button[aria-label='Add context']` (thấy trong `confirm.json`), chip sau khi đính kèm chưa có dump thật | Chưa có `/dump attachment` | ⏳ Chờ Chặng 4 |

---

## 4. Đồng thời, Khóa lượt chạy & Xử lý Lỗi

1. **Khóa tương tác (`_turn_lock`):**
   - Các lệnh **chỉ đọc** (`/status`, `/shot`, `/inspect`, `/dump`) và **bấm duyệt quyền** (`cb_approve`) **không bị chặn** bởi `_turn_lock` (bắt buộc phải chạy được ngay khi Agent đang chạy và dừng chờ xác nhận).
   - Các lệnh **thao tác ghi/chuyển UI** (gửi prompt, chọn model, đính kèm file) dùng `_turn_lock` tuần tự để tránh đụng nhau trên DOM.
2. **Vòng theo dõi duyệt quyền (`_approval_watcher_loop` & `_execute_turn`):**
   - Theo dõi `_active_approval_fp`: chỉ bỏ qua trùng lặp khi **cùng 1 hộp thoại vẫn đang đứng nguyên trên màn hình**. Ngay khi hộp thoại biến mất (`approval is None`), tự reset `_active_approval_fp = None` để mọi lần xin phép tiếp theo (kể cả cùng 1 lệnh) đều tự động đẩy lên Telegram.
   - Khi người dùng bấm duyệt trên Telegram: click chọn option → đợi `180ms` → click `Submit` → **verify sau 0.6s xem hộp thoại đã biến mất chưa** rồi mới sửa tại chỗ thành `[OK] Đã chọn: ...` và gỡ nút.
3. **Tin nhắn dài & Định dạng Telegram:**
   - Tin nhắn > 3850 ký tự được tách thông minh theo đoạn/dòng và tự đóng/mở lại fenced code block (` ``` `).
   - Phản hồi rất dài (> `MAX_INLINE_CHARS`, mặc định 12,000 ký tự) gửi tóm tắt + đính kèm `response.md`.
   - Thẻ duyệt quyền gửi **Text-first** (không tự đẩy ảnh để nhanh, nhẹ và đọc trọn câu hỏi; ảnh chỉ chụp & gửi khi bấm nút `[ Ảnh gốc ]`).

---

## 5. Quy chuẩn Bảo mật & Vận hành trên Windows

- **Cấm leo thang quyền & trích xuất file từ xa:**
  - Không triển khai đổi chế độ quyền Agent (`/perm`: `Request Review` / `Auto` / `Turbo`) qua Telegram; mức quyền chỉ đổi trực tiếp trên laptop.
  - Không triển khai đọc/tải/grep nội dung file cục bộ (`/cat`, `/find`) hay lưu trữ/ẩn hội thoại (`/archive`) qua Telegram để tránh rò rỉ dữ liệu qua kênh không E2EE.
- **Loopback-only CDP:** `Settings._validate_host` chỉ cho phép `127.0.0.1`, `localhost`, `::1`; từ chối khởi động nếu cấu hình IP ngoài.
- **Fail-closed Allowlist:** `AllowlistMiddleware` từ chối khởi động bot nếu `ALLOWED_USER_IDS` trống hoặc sai định dạng số; chặn im lặng mọi Telegram User ID không thuộc danh sách.
- **Chống Sleep an toàn:** `AwakeGuard` dùng Win32 `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` giữ máy thức mà vẫn cho phép khóa màn hình bằng `Win + L`.
- **An toàn File local (khi mở ở Chặng 4–5):**
  - Mọi đường dẫn đi qua `safe_resolve(root, rel_path)` kiểm tra `is_relative_to(root)` chống Path Traversal.
  - Chặn đọc/tải/tìm kiếm file nhạy cảm (`.env`, `.env.*` trừ `.env.example`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `credentials.json`, `secrets.*`).
  - Lệnh `git` luôn chạy qua `asyncio.create_subprocess_exec` (không `shell=True`, timeout 10s).
  - File tải lên từ Telegram lưu riêng trong `_remote_uploads/` (gitignored), giới hạn `MAX_UPLOAD_MB=20`, tự dọn file cũ hơn 24 giờ.

---

## 6. Lộ trình 5 Chặng & Tiêu chuẩn Nghiệm thu

**Quy trình bắt buộc cho MỌI chặng:**
`Chụp /dump <tên> thật` → `Đọc JSON xác nhận selector` → `Viết unit test trước (fail)` → `Code gọn đúng phạm vi chặng` → `Chạy uv run pytest -v (pass 100%)` → `Bạn test E2E trên Telegram xác nhận OK` → `Khóa chặng & sang chặng kế tiếp`.

### Chặng 1 — Tái cấu trúc Lõi sạch + Chốt dứt điểm Duyệt quyền Confirm ✅ HOÀN THÀNH
- **Phạm vi code:**
  - Tái cấu trúc sang gói `driver/` (`models.py`, `dom_helpers.py`, `chat.py`, `approval.py`) và `handlers/` (`core.py`, `approval.py`).
  - **Dọn sạch tạm thời** toàn bộ code suy đoán chưa verify của Chặng 2–5.
  - Hoàn thiện duyệt quyền Confirm từ `confirm.json`, `confirm.png`, `mcptool.json` theo giao diện Text-first (toàn bộ lựa chọn tự xuống dòng trong thân tin nhắn + nút `[ Chọn 1 ] [ Chọn 2 ] [ Chọn 3 ]` + `[ Skip ] [ Ảnh gốc ]`).
- **Checklist nghiệm thu E2E (Telegram):**
  - [x] Gửi prompt thường → nhận tin trạng thái live `[RUN]` → xong tự xóa tin `[RUN]` và trả về câu trả lời sạch.
  - [x] `/menu`, `/status`, `/shot`, `/stop`, `/new`, `/inspect`, `/dump` hoạt động chuẩn.
  - [x] Ở chế độ `Request Review`, chạy lệnh cần duyệt → Telegram tự bật thẻ `[CONFIRM]` Text-first hiển thị đủ câu hỏi + lệnh + lựa chọn không bị che chữ.
  - [x] Bấm duyệt trên Telegram → Antigravity thực thi thật và thẻ tự sửa thành `[OK] Đã chọn: ...` (gỡ nút).

### Chặng 2 — Chuyển đổi `/projects` & `/chats` (Đúng đoạn chat thật) ✅ HOÀN THÀNH
- **Điều kiện vào chặng:** Chặng 1 OK + bằng chứng DOM sidebar thật (`dom_report.json`, `confirm.json`).
- **Phạm vi code:** Đã tạo `driver/navigation.py` và `handlers/navigation.py` (`/projects`, `/chats`).
- **Checklist nghiệm thu E2E:**
  - [x] `/projects` bung đúng project (không đóng nhầm nếu đang mở) và liệt kê đúng các chat thuộc project đó.
  - [x] Bấm chọn 1 chat khác trong `/chats` → Antigravity **chuyển đúng cửa sổ/URL `/c/<id>`**, verify thành công.
  - [x] Gửi 1 prompt thử ngay sau khi chuyển chat → prompt đi vào **đúng đoạn chat mới chọn** (không rơi về chat cũ).

### Chặng 3 — Chọn Model + Mức Thinking Effort (gồm `Extra-High`) & `Orchestrator` theo cơ chế Hover ✅ HOÀN THÀNH
- **Điều kiện vào chặng:** Chặng 2 OK + chụp `/dump model` & `/dump Orchestrator` ngay lúc hover popup Model & Effort đang mở trên Antigravity.
- **Phạm vi code:** Đã tạo `driver/model.py` và `handlers/model.py` (`/model`, `/effort` theo đúng DOM thật từ `/dump model` & `/dump Orchestrator`; loại bỏ hoàn toàn `/perm` vì lý do bảo mật).
- **Checklist nghiệm thu E2E:**
  - [x] `/model` hiển thị đúng Model hiện tại và danh sách Model thật trên app (gồm `Orchestrator`).
  - [x] Chọn 1 Model (hoặc `Orchestrator` → model con) → hiển thị đúng danh sách mức Effort hỗ trợ (gồm `Low`, `Medium`, `High`, `Extra High`).
  - [x] Bấm đổi Model và đổi mức Effort → đọc lại `data-model-label` trên app xác nhận đã đổi thật.

### Chặng 4 — Đính kèm Ảnh / File & Gỡ đính kèm (`/draft`, `/clear`)
- **Điều kiện vào chặng:** Chặng 3 OK + chụp `/dump attachment` ngay lúc đã đính kèm 1–2 ảnh/file vào khung chat Antigravity.
- **Phạm vi code:** Thêm `driver/draft.py` và `handlers/draft.py` (nhận ảnh/file/album `MediaGroup`, xem chip đính kèm `/draft`, gỡ từng ảnh, xóa sạch `/clear`).
- **Checklist nghiệm thu E2E:**
  - [ ] Gửi 1 ảnh + 1 file PDF không caption → xác nhận chip xuất hiện trong khung chat Antigravity.
  - [ ] Gửi Album 2–3 ảnh cùng lúc → tất cả đều đính kèm thành công, không báo bận.
  - [ ] Bấm `❌ Gỡ file` và `/clear` → xác nhận chip biến mất thật trên Antigravity (verify số chip giảm về 0).
  - [ ] Gửi ảnh kèm caption → Agent đọc được ảnh và trả lời đúng.

### Chặng 5 — Các Chức năng Phụ An toàn (`/files`, `/diff`, `/last`, Queue, `/history`, `/rename`, `/undo`)
- **Điều kiện vào chặng:** Chặng 1–4 đều OK. Với các chức năng phụ đụng UI Antigravity (`/history`, `/rename`, `/undo`), chụp `/dump` xác nhận từng selector trước khi viết.
- **Phạm vi code:**
  - Bổ sung `workspace.py` & `handlers/workspace.py` (`/files` chỉ liệt kê cây thư mục/tên file, `/diff` xem `git status` & `git diff`; **đã gỡ bỏ `/cat`, `/find` và `/archive`**).
  - Bổ sung `/last`, hàng đợi prompt khi bận, và các tiện ích hội thoại an toàn (`/history`, `/rename`, `/undo`).
- **Checklist nghiệm thu E2E:**
  - [ ] `/files` liệt kê đúng cây thư mục, ẩn/chặn file nhạy cảm (`.env`, `*.key`, ...) và chặn Path Traversal.
  - [ ] `/diff` hiển thị đúng `git status` & `git diff`.
  - [ ] `/last` và hàng đợi prompt hoạt động trơn tru khi gửi tin lúc Agent đang chạy.

---

## 7. Chiến lược Kiểm thử (2 Tầng)

1. **Tầng 1 — Unit Tests tự động (`uv run pytest -v`):**
   - `tests/test_config.py`: validate `.env`, loopback CDP, fail-closed allowlist.
   - `tests/test_formatting.py`: tách tin nhắn giữ nguyên code block, escape HTML, định dạng thẻ duyệt quyền text-first.
   - `tests/test_cdp_driver.py`: mock `CDPTransport` kiểm tra logic parse DOM, gọi đúng `click_at`/`hover_at`, và logic Post-Action Verification của từng chặng.
   - `tests/test_workspace.py` *(Chặng 5)*: Path Traversal, chặn file nhạy cảm khi liệt kê `/files`, `git diff` trên temp Git repo thật.
2. **Tầng 2 — Nghiệm thu E2E thực tế trên Telegram:**
   - Thực hiện đúng checklist của chặng đang làm trên Antigravity 2.0 + điện thoại thật. Chỉ đánh dấu hoàn thành chặng khi người dùng xác nhận **OK**.

---

## 8. Thiết kế Giao diện, UI & UX trên Telegram

> **Triết lý UI/UX:** Gọn cực đại, tốc độ cao, tối ưu thao tác 1 tay trên điện thoại, **tiếng Việt tối giản kiểu developer** (1 dòng ngắn gọn, hạn chế tối đa emoji, không rác khung chat).

### 8.1. Mô hình Điều hướng (2 Lớp gọn)
1. **Lớp 1 — Menu lệnh `/` (Telegram `set_my_commands`):**
   - Chỉ đăng ký các lệnh thuộc **những chặng đã nghiệm thu** (Chặng 1: `/menu`, `/status`, `/shot`, `/stop`, `/new`, `/inspect`, `/dump`).
   - Mô tả lệnh ngắn gọn 3–6 từ tiếng Việt.
2. **Lớp 2 — Bảng điều khiển nhanh Inline (`/menu` & nút trên `/status`):**
   - **Không dùng Reply Keyboard** (tránh che mất bàn phím gõ prompt trên điện thoại).
   - `/menu` mở 1 bảng nút inline gọn 2 cột cho các tác vụ nhanh của những chặng hiện đang bật (vd ở Chặng 1: `[Trạng thái] [Ảnh màn hình]` / `[Chat mới] [Dừng tác vụ]` / `[Inspect DOM] [Dump DOM]`).

### 8.2. Quy tắc Quản lý Tin nhắn (Ultra-Clean Chat)
- **Điều hướng tại chỗ (`edit_text`):** Toàn bộ luồng chọn nhiều bước (`/menu`, và các chặng sau: Project → Chat → Model → Effort → Files) phải **chỉnh sửa trực tiếp trên cùng 1 tin nhắn** (có nút `← Quay lại` khi vào bước con), không xả nhiều tin nhắn mới.
- **Tự xóa tin nhắn trạng thái (`delete_message`):** Tin nhắn trạng thái live (`Đang xử lý...`) **tự động bị xóa ngay khi Agent trả lời xong thành công**, để khung chat Telegram chỉ còn lại đúng **Prompt của bạn + Câu trả lời của Agent**. *(Chỉ giữ lại tin trạng thái nếu tác vụ lỗi hoặc mất kết nối CDP.)*
- **Chống bấm nhầm 2 lần:** Mọi thẻ có hành động một lần (như thẻ Duyệt quyền Confirm) sau khi bấm xong và verify thành công phải **gỡ toàn bộ bàn phím inline (`reply_markup=None`)** và sửa thành 1 dòng xác nhận ngắn.

### 8.3. Wireframe các Màn hình Cốt lõi

#### A. Tin nhắn Trạng thái Live (trong lúc Agent đang chạy)
Cập nhật mỗi `3–4s`, tự động xóa khi xong:
```text
[RUN] 00:14 — Đang chạy: echo hello
Cửa sổ: Pre-Phase 2 Testing Checklist

[ Dừng ]  [ Ảnh màn hình ]
```

#### B. Câu trả lời của Agent (sau khi xong)
- Xóa tin `[RUN]`, gửi câu trả lời sạch, **không chèn header/footer thừa**.
- Giữ nguyên định dạng code block khi tách tin > 3850 ký tự; nếu > `MAX_INLINE_CHARS` (12,000 ký tự) gửi 1 đoạn tóm tắt ngắn + file `response.md`.

#### C. Thẻ Duyệt quyền Confirm / Hỏi xác nhận (Text-First)
Gửi **chỉ Text + Nút bấm** (không tự gửi ảnh để nhanh, nhẹ và không bị cắt chữ). Vì nút Inline Telegram không tự xuống dòng, **toàn bộ nội dung đầy đủ của từng lựa chọn được in ngay trong phần thân tin nhắn** (tự xuống dòng trên mọi màn hình điện thoại), còn bàn phím bên dưới dùng nút số gọn để bấm 1 chạm:
```text
[CONFIRM] Allow run echo hello command?

echo hello

Lựa chọn:
1. Yes, allow this time
2. Yes, and always allow 'echo hello' in this conversation
3. Yes, and always allow 'echo hello'

[ Chọn 1 ]  [ Chọn 2 ]  [ Chọn 3 ]
[ Skip ]    [ Ảnh gốc ]
```
- **Quy tắc bố cục nút:** Các lựa chọn đánh số xếp nút gọn `[ Chọn 1 ] [ Chọn 2 ] [ Chọn 3 ]` (tối đa 3 nút/hàng); hàng cuối đặt `[ Skip ]` và `[ Ảnh gốc ]`.
- **Khi bấm `[ Ảnh gốc ]`:** Mới gọi CDP chụp crop đúng khung câu hỏi và gửi ảnh (không tắt thẻ Confirm).
- **Sau khi bấm chọn `1`/`2`/`3`/`Skip` và verify thẻ đã biến mất trên app:**
  Sửa tại chỗ tin nhắn Confirm thành đúng 1 dòng gọn (gỡ toàn bộ nút):
  ```text
  [OK] Đã chọn: 1. Yes, allow this time
  ```

#### D. Bảng Trạng thái (`/status`) & Bảng Điều khiển (`/menu`)
```text
[STATUS] Antigravity 2.0
Cửa sổ: Pre-Phase 2 Testing Checklist
Trạng thái: Rảnh | Ô nhập: OK | Phản hồi: 12

[ Ảnh màn hình ]  [ Chat mới ]
[ Kiểm tra DOM ]  [ Dump DOM ]
```

### 8.4. Ngôn ngữ, Tông giọng & Phản hồi Lỗi (Developer Minimalist)
- **Ngôn ngữ:** Tiếng Việt tối giản, câu 1 dòng ngắn gọn, hạn chế tối đa emoji — dùng tiền tố tag chuẩn dễ quét mắt:
  - `[OK]` — thao tác đã verify thành công trên DOM
  - `[RUN]` — Agent đang xử lý
  - `[CONFIRM]` — chờ xác nhận quyền / câu hỏi
  - `[WARN]` — cảnh báo hoặc post-action verify chưa thấy trạng thái đổi
  - `[ERR]` — lỗi CDP / hệ thống / bị chặn bảo mật
- **Callback Toast (`query.answer`):** Luôn phản hồi ngay (<200ms) bằng 1 cụm ngắn (vd `Đang duyệt...`, `Đã dừng`, `Thẻ đã hết hạn`) để người dùng không thấy icon đồng hồ quay treo trên nút bấm Telegram.
- **Thông báo lỗi có hướng xử lý:** Luôn gói trong 1–2 dòng kèm đúng 1 gợi ý hành động:
  ```text
  [ERR] Không thấy thẻ xác nhận trên màn hình — thử /shot hoặc /dump confirm
  ```


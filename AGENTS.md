# Project Rules — antigravity-telegram-remote

Mọi phiên làm việc trong dự án này bắt buộc tuân thủ các luật sau (chi tiết kiến trúc xem [DESIGN.md](./DESIGN.md)):

1. **Viết test trước, code sau (TDD):**
   - Trước khi viết hoặc sửa mã nguồn trong `src/`, **bắt buộc viết unit test trong `tests/` trước** và chạy `uv run pytest -v` xác nhận test mới fail đúng lý do.
   - Sau đó mới viết phần code tối thiểu cần thiết để toàn bộ test suite pass 100%.
2. **Evidence-First (Có DOM thật mới viết code):**
   - Không đoán CSS selector hay luồng UI; chỉ triển khai dựa trên dữ liệu đã chụp thật trong `_inspect_output/<tên>.json` qua `/dump <tên>`.
3. **Tuyệt đối không viết comment vào code:**
   - Không dùng `#`, `//`, `/* ... */` hay docstring trong bất kỳ file mã nguồn hay test nào (`src/`, `tests/`).
4. **Native Input & Post-Action Verification:**
   - Ưu tiên sự kiện native CDP (`click_at`, `hover_at`, phím thật) và luôn đọc lại DOM xác minh trạng thái đã đổi trước khi trả `[OK]`.
5. **Làm chắc từng chặng theo `DESIGN.md`:**
   - Chỉ đụng đúng phạm vi chặng hiện tại và tận dụng tối đa code cũ đã kiểm chứng.

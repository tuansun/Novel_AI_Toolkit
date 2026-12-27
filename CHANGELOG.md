# Changelog

Mọi thay đổi đáng chú ý của **Novel AI Toolkit Studio** được ghi nhận tại đây.

## [2.0.0] — 2026-12-27

### Added
- **Local Web GUI Studio** (FastAPI + HTML/CSS/JS thuần, không cần build Node): hỗ trợ 4 chế độ **Đọc / Chỉnh sửa / Viết theo cảnh / AI Biên tập + Diff**, mở được cả qua mạng Wi-Fi LAN.
- **Hệ thống Ký ức 4 Tầng** trên SQLite WAL + **FTS5 (`unicode61`)**:
  - Tầng 1: Story Bible có lọc (`characters.prompt_card`, `world_rules` theo độ ưu tiên).
  - Tầng 2: Live World State Ledger + Mỏ neo nối tiếp ~300 từ cuối cảnh/chương trước.
  - Tầng 3: Rolling Arc Digest + tóm tắt 2 chương gần nhất (kèm hộp thoại duyệt/sửa trước khi lưu).
  - Tầng 4: Truy hồi sự thật canon tiếng Việt an toàn qua SQLite FTS5 BM25.
- **Strict Token Budget Compiler** tối ưu cho máy **16GB RAM / 6GB VRAM** (`4K chặt`, `8K cân bằng`, `16K mở rộng`) kèm thanh đo token theo từng tầng trước khi gọi LLM.
- **Đa máy chủ Local LLM**: preset sẵn cho **Unsloth Studio** (`:8888/v1`), **LM Studio** (`:1234/v1`), **Ollama** (`:11434/v1`), và Custom OpenAI-compatible; streaming SSE, tự lọc `<think>...</think>`, parse JSON phòng thủ.
- **Anti-Slop & Anti-Loop Guard**: tích hợp trực tiếp `NoiDungCam.md` và `CauTrucCam.md`, phát hiện lặp câu, lặp cụm 5 từ trong đoạn và trùng lặp giữa các cảnh/chương.
- **Giao diện Editorial 3 chế độ**: Hệ thống / Sáng (Giấy) / Tối (Đêm), native `<dialog>`, renderer Markdown offline an toàn.
- Bộ kiểm thử tự động (`pytest`: API, memory/budget, quality guard) và GitHub Actions CI.

### Removed
- Loại bỏ các script CLI cũ (`viettieuthuyet*.py`, `Bien_Tap.py`, `read_app.py`) để chuyển hẳn sang kiến trúc v2.0.

## [1.0.0] — Bản thảo đầu
- Bộ script Python dòng lệnh viết tiểu thuyết qua LM Studio dựa trên 3 định luật Brandon Sanderson.
- Các tài liệu quy tắc: `KyThuatViet.md`, `NoiDungCam.md`, `CauTrucCam.md`, `Tac_Gia.md`.

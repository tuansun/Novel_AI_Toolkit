<div align="center">

# 🖋️ Novel AI Toolkit Studio

**Local-First Web Studio sáng tác tiểu thuyết dài hơi bằng Local LLM — thiết kế riêng cho máy 16GB RAM / 6GB VRAM.**

*Giải quyết triệt để bài toán đứt gãy mạch truyện, lệch cốt truyện và vòng lặp giữa các chương bằng **Hệ thống Ký ức 4 Tầng** trên SQLite FTS5.*

[![CI](https://github.com/tuansun/Novel_AI_Toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/tuansun/Novel_AI_Toolkit/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Local%20API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite FTS5](https://img.shields.io/badge/Memory-SQLite%20FTS5-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/fts5.html)
[![VRAM](https://img.shields.io/badge/Target-6GB%20VRAM%20%7C%2016GB%20RAM-9A4A24)](#%EF%B8%8F-cấu-hình-tối-ưu-16gb-ram--6gb-vram)
[![License: MIT](https://img.shields.io/badge/License-MIT-2F6653.svg)](LICENSE)

[**Tính năng nổi bật**](#-tính-năng-nổi-bật) · [**Giao diện**](#-xem-trước-giao-diện) · [**Kiến trúc Ký ức 4 Tầng**](#-kiến-trúc-ký-ức-4-tầng) · [**Cài đặt nhanh**](#-bắt-đầu-trong-2-phút) · [**Phân vai & Pháp lý**](#-phân-vai-phát-triển--pháp-lý)

</div>

---

## 🖼️ Xem trước giao diện

| Chế độ Viết theo Cảnh & Ngân sách Token (Sáng — Giấy) | Chế độ Đọc Văn học (Tối — Đêm) |
| :---: | :---: |
| ![Novel AI Studio Light Mode](docs/assets/studio-light.png) | ![Novel AI Studio Dark Reader](docs/assets/studio-dark-reader.png) |

<p align="center">
  <img src="docs/assets/memory-vault-dark.png" alt="Kho Ký ức 4 Tầng & Tìm kiếm SQLite FTS5" width="90%">
  <br>
  <em>Kho Ký ức 4 Tầng: Sổ Trạng thái Thế giới, Rolling Arc Digest và Truy hồi sự thật Canon bằng SQLite FTS5.</em>
</p>

---

## ⚡ Tại sao nâng cấp từ CLI v1.0 lên Studio v2.0?

| Khía cạnh | Phiên bản cũ (CLI v1.0) | Novel AI Studio v2.0 |
| :--- | :--- | :--- |
| **Giao diện** | Dòng lệnh + script đọc rời (`read_app.py`) | **Web GUI hợp nhất**: Đọc / Sửa Markdown / Viết theo Cảnh / AI Biên tập + Diff (mở được qua Wi-Fi LAN) |
| **Trí nhớ liên chương** | Chỉ truyền 3 câu tóm tắt chương trước | **Ký ức 4 Tầng** (Story Bible lọc động + World State Ledger + Rolling Arc + FTS5 BM25) |
| **Chống lặp & sáo rỗng** | Chỉ nhắc bằng prompt mềm | **Bộ quét xác định (Deterministic Guard)**: đối chiếu `NoiDungCam.md`, cụm 5 từ lặp nội bộ & liên chương, cảnh báo thoại dài |
| **Kiểm soát VRAM 6GB** | Dễ tràn context khi chat dài | **Strict Token Budget Compiler**: đo và nén theo định mức 4K / 8K / 16K trước khi gửi prompt |
| **Local LLM hỗ trợ** | Chỉ hardcode LM Studio `:1234` | **Unsloth Studio** (`:8888`), **LM Studio** (`:1234`), **Ollama** (`:11434`) & mọi API OpenAI-compatible |
| **Quyền kiểm soát** | Chạy auto-loop khó chỉnh giữa chừng | **Human-in-the-loop**: duyệt & sửa tay tóm tắt, trạng thái nhân vật, nút thắt trước khi lưu ký ức |
| **Dữ liệu & Quyền riêng tư** | File rời rạc | **100% Local-First** — SQLite + Markdown trên máy của bạn, không gửi bản thảo lên cloud |

---

## 🧠 Kiến trúc Ký ức 4 Tầng

Đây là lõi kỹ thuật quan trọng nhất của v2.0, giải quyết vấn đề mỗi chương bị rời rạc hoặc lặp lại như một truyện khác trên model nhỏ `4K–8K`:

```mermaid
flowchart TB
    subgraph T1["Tầng 1 — Story Bible (Có lọc)"]
        C["Nhân vật liên quan<br/>(prompt_card siêu gọn)"]
        W["Luật thế giới & Giới hạn<br/>(Định luật Sanderson)"]
    end

    subgraph T2["Tầng 2 — Trạng thái Sống"]
        WS["World State Ledger<br/>(Thời gian, Vị trí, Thương tích, Vật phẩm, Nút thắt)"]
        AN["Mỏ neo nối tiếp<br/>(~300 từ cuối cảnh/chương trước)"]
    end

    subgraph T3["Tầng 3 — Tóm tắt Đa tầng"]
        ARC["Rolling Arc Digest"]
        SUM["2 Chương gần nhất"]
    end

    subgraph T4["Tầng 4 — Truy hồi Dài hạn"]
        FTS["SQLite FTS5 (BM25)<br/>unicode61 tiếng Việt an toàn"]
    end

    T1 & T2 & T3 & T4 --> COMP["Strict Token Budget Compiler<br/>(Đóng gói chặt trong 4K / 8K / 16K)"]
    COMP --> LLM["Local LLM Server<br/>Unsloth Studio · LM Studio · Ollama"]
    LLM --> SSE["Streaming SSE vào Editor<br/>(Tự lọc thẻ &lt;think&gt;)"]
    SSE --> GUARD["Anti-Slop &amp; Anti-Loop Guard<br/>(NoiDungCam · 5-gram · CauTrucCam)"]
    GUARD --> REV["Human Review Dialog<br/>(Duyệt &amp; cập nhật Ký ức)"]
    REV --> WS & ARC & FTS
```

---

## ✨ Tính năng nổi bật

- **Viết theo Cảnh (Scene-Driven Pipeline):** Chia chương thành 3–6 thẻ cảnh rõ *Địa điểm, POV, Nhân vật có mặt, Mục tiêu, Xung đột & Cái giá (Sanderson), Móc nối cảnh sau* — chặn đứng kiểu viết lan man không điểm đích.
- **Thanh đo Ngân sách Token trực quan:** Hiển thị chính xác từng tầng ký ức tiêu tốn bao nhiêu token và cho phép xem toàn bộ prompt trước khi bấm viết.
- **AI Biên tập (Block Proofreader + Diff):** Tự động chia chương thành các khối ~350 từ giữ mạch nối, hỗ trợ 4 chế độ (*Gọt giũa Show Don't Tell, Diệt từ cấm AI, Siết nhịp thoại, Chỉ đạo tùy chỉnh*) và so sánh Diff trước khi áp dụng.
- **Trình đọc Văn học Responsive:** Hỗ trợ font serif dễ đọc, chế độ **Hệ thống / Sáng (Giấy) / Tối (Đêm)** không nháy màn hình, và truy cập trực tiếp từ điện thoại/tablet cùng mạng Wi-Fi nội bộ.
- **Tự động lọc Reasoning Tags:** Bóc tách sạch thẻ `<think>...</think>` cho các dòng model suy luận (Qwen3, DeepSeek) ngay trong luồng stream SSE.
- **Xuất bản sạch:** Xuất chương lẻ, toàn bộ tiểu thuyết hoặc **Story Bible + Kho Ký ức** ra Markdown chuẩn trong `exports/`.

---

## 🛠️ Cấu hình tối ưu 16GB RAM / 6GB VRAM

| Preset trong Studio | Context Window | Max Output | Model gợi ý | Cài đặt khuyến nghị |
| :--- | :---: | :---: | :--- | :--- |
| **8K cân bằng *(Mặc định)*** | `8192` | `1000` | **Qwen 2.5 / Qwen 3 7B–8B** hoặc **Llama 3.1 8B** (`Q4_K_M`) | Bật **Flash Attention** + **KV Cache Q8_0** |
| **4K chặt** | `4096` | `700` | Model 7B–8B `Q4_K_M` khi không nén KV cache | Giữ `repeat_penalty ≈ 1.12` |
| **16K mở rộng** | `16384` | `1200` | Model **3B–4B** (`Q4/Q6`) hoặc offload một phần layer sang RAM | KV Cache `Q8_0` |

### Kết nối Local LLM
- **Unsloth Studio:** Bật API server (mặc định `http://localhost:8888/v1`), dán API key `sk-unsloth-...` (nếu bật) → chọn preset **Unsloth Studio** trong hộp thoại cấu hình.
- **LM Studio:** Nạp model → tab **Developer** → **Start Server** (`http://localhost:1234/v1`) → chọn preset **LM Studio**.
- **Ollama:** Đảm bảo Ollama đang chạy (`http://localhost:11434/v1`) → chọn preset **Ollama**.

---

## 🚀 Bắt đầu trong 2 phút

```bash
git clone https://github.com/tuansun/Novel_AI_Toolkit.git
cd Novel_AI_Toolkit
pip install -r requirements.txt
python run.py
```

Mở trình duyệt:
- **Máy tính:** `http://localhost:8000`
- **Điện thoại / Tablet cùng Wi-Fi:** xem địa chỉ `Mạng LAN` hiển thị ngay trên terminal.

> Bấm nút **Kết nối LLM** góc trên phải → **Kiểm tra kết nối & Tải Model** → **Lưu cấu hình** → tạo dự án đầu tiên và bắt đầu xây dựng thế giới.

---

## 📁 Cấu trúc mã nguồn

```text
Novel_AI_Toolkit/
├── run.py                      # Điểm khởi chạy duy nhất (localhost + LAN)
├── requirements.txt            # Phụ thuộc Python tối giản, nhẹ RAM
├── backend/
│   ├── config.py               # Đường dẫn, provider presets & 6GB VRAM presets
│   ├── database.py             # SQLite WAL + FTS5 (truy hồi tiếng Việt an toàn)
│   ├── models.py               # Schema Pydantic v2
│   ├── rules_loader.py         # Đọc/ghi & parse 4 file quy tắc Markdown
│   ├── llm_client.py           # OpenAI-compatible SSE client & <think> filter
│   ├── token_budget.py         # Ước lượng token tiếng Việt & ContextCompiler
│   ├── memory_engine.py        # Ký ức 4 tầng, chunked extract & commit có duyệt tay
│   ├── quality_checker.py      # Anti-slop, 5-gram anti-loop & CauTrucCam guard
│   ├── writing_engine.py       # Worldbuilding, scene planner, SSE writer & editor
│   ├── exporter.py             # Xuất bản thảo Markdown & Story Bible
│   └── routes/                 # API REST & SSE theo module
├── frontend/                   # Web GUI thuần HTML/CSS/JS (không cần Node build)
├── tests/                      # Bộ kiểm thử pytest (API, memory/budget, quality)
├── docs/assets/                # Ảnh chụp màn hình giao diện thực tế
├── KyThuatViet.md              # 3 Định luật Sanderson, cấu trúc 3 hồi, Show Don't Tell
├── NoiDungCam.md               # Danh sách từ/cụm từ AI cấm (kết nối trực tiếp bộ quét)
├── CauTrucCam.md               # Lỗi cấu trúc tự sự cần tránh
└── Tac_Gia.md                  # Danh sách tác giả tham khảo
```

---

## 🧪 Kiểm thử

```bash
pip install pytest
python -m pytest -v
```

Tự động kiểm tra trên GitHub Actions (`.github/workflows/ci.yml`) ở mỗi lần push/PR vào `main`.

---

## 🗺️ Lộ trình phát triển

- [ ] Xuất bản thêm định dạng `.epub` / `.docx` sẵn sàng đọc trên máy đọc sách.
- [ ] Tích hợp Semantic Embedding tùy chọn (nhẹ, chạy CPU/ONNX) bổ sung cho SQLite FTS5.
- [ ] Quản lý nhiều nhánh cốt truyện (Branching Outline / Alternate Drafts).
- [ ] Theo dõi lịch sử thay đổi Ký ức (Memory Diff & Rollback theo chương).
- [ ] Hỗ trợ song ngữ Việt–Anh mượt mà hơn cho từ điển thuật ngữ thế giới (Glossary Lock).

---

## 🤝 Phân vai phát triển & Pháp lý

| Vai trò | Phụ trách |
| :--- | :--- |
| **Chủ dự án · Ý tưởng · Đánh giá sản phẩm · Trách nhiệm pháp lý** | **[@tuansun](https://github.com/tuansun)** |
| **Lập trình & Kiến trúc kỹ thuật (Coder / Dev)** | Phát triển cùng trợ lý AI lập trình theo định hướng và kiểm duyệt của chủ dự án |

- **Lưu ý bản quyền & pháp lý:** Toàn bộ ý tưởng sản phẩm, định hướng tính năng, đánh giá chất lượng và trách nhiệm pháp lý đối với dự án thuộc về **[@tuansun](https://github.com/tuansun)**. Người dùng cuối tự chịu trách nhiệm về nội dung sáng tác được tạo ra từ các mô hình LLM bên thứ ba chạy cục bộ trên thiết bị của mình.
- **Giấy phép:** Phân phối theo giấy phép [**MIT License**](LICENSE).
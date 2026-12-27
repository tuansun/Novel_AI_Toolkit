"""Application paths, local LLM provider presets, and 6GB VRAM hardware presets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "novel_toolkit.db"
EXPORTS_DIR = BASE_DIR / "exports"
FRONTEND_DIR = BASE_DIR / "frontend"

RULES_FILES: dict[str, dict[str, str]] = {
    "craft": {
        "filename": "KyThuatViet.md",
        "title": "Kỹ thuật viết",
        "description": "3 định luật Sanderson, cấu trúc 3 hồi và quy tắc Show Don't Tell.",
    },
    "banned_phrases": {
        "filename": "NoiDungCam.md",
        "title": "Từ & cụm từ cấm",
        "description": "Danh sách anti-slop dùng trực tiếp để quét lỗi và lọc văn phong.",
    },
    "anti_patterns": {
        "filename": "CauTrucCam.md",
        "title": "Cấu trúc cấm",
        "description": "Các lỗi cấu trúc tự sự (thoại quá dài, Deus Ex Machina, nhân vật phẳng...).",
    },
    "authors": {
        "filename": "Tac_Gia.md",
        "title": "Tác giả tham khảo",
        "description": "Danh mục tác giả và tác phẩm tham chiếu phong cách.",
    },
}

PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "lm_studio": {
        "id": "lm_studio",
        "label": "LM Studio",
        "base_url": "http://localhost:1234/v1",
        "api_key": "lm-studio",
        "note": "Mặc định bật Local Server ở cổng 1234 trong tab Developer.",
    },
    "unsloth_studio": {
        "id": "unsloth_studio",
        "label": "Unsloth Studio",
        "base_url": "http://localhost:8888/v1",
        "api_key": "",
        "note": "Mặc định cổng 8888. Nếu bật API key, dán khóa sk-unsloth-... từ phần Settings.",
    },
    "ollama": {
        "id": "ollama",
        "label": "Ollama",
        "base_url": "http://localhost:11434/v1",
        "api_key": "ollama",
        "note": "Endpoint OpenAI-compatible tích hợp sẵn của Ollama.",
    },
    "custom": {
        "id": "custom",
        "label": "Custom OpenAI-Compatible",
        "base_url": "http://localhost:8080/v1",
        "api_key": "",
        "note": "Dùng cho llama.cpp server, KoboldCpp, vLLM hoặc endpoint nội bộ khác.",
    },
}

VRAM_PRESETS: dict[str, dict[str, Any]] = {
    "tight_4k": {
        "id": "tight_4k",
        "label": "4K chặt (6GB VRAM không nén KV)",
        "context_window": 4096,
        "max_output_tokens": 700,
        "temperature": 0.70,
        "top_p": 0.90,
        "repeat_penalty": 1.12,
        "note": "An toàn cho model 7B-8B Q4 khi không bật KV cache Q8_0 hoặc khi chạy song song nhiều ứng dụng.",
    },
    "balanced_8k": {
        "id": "balanced_8k",
        "label": "8K cân bằng (Khuyến nghị 16GB RAM / 6GB VRAM)",
        "context_window": 8192,
        "max_output_tokens": 1000,
        "temperature": 0.72,
        "top_p": 0.90,
        "repeat_penalty": 1.10,
        "note": "Tối ưu cho Qwen 7B / Llama 8B Q4_K_M kèm KV Cache Q8_0 và Flash Attention.",
    },
    "extended_16k": {
        "id": "extended_16k",
        "label": "16K mở rộng (Model 3B-4B hoặc offload RAM)",
        "context_window": 16384,
        "max_output_tokens": 1200,
        "temperature": 0.72,
        "top_p": 0.90,
        "repeat_penalty": 1.08,
        "note": "Phù hợp model nhỏ 3B-4B hoặc chấp nhận offload một phần layer sang 16GB RAM.",
    },
}

DEFAULT_LLM_CONFIG: dict[str, Any] = {
    "provider": "lm_studio",
    "base_url": PROVIDER_PRESETS["lm_studio"]["base_url"],
    "api_key": PROVIDER_PRESETS["lm_studio"]["api_key"],
    "model": "local-model",
    "vram_preset": "balanced_8k",
    "context_window": VRAM_PRESETS["balanced_8k"]["context_window"],
    "max_output_tokens": VRAM_PRESETS["balanced_8k"]["max_output_tokens"],
    "temperature": VRAM_PRESETS["balanced_8k"]["temperature"],
    "top_p": VRAM_PRESETS["balanced_8k"]["top_p"],
    "repeat_penalty": VRAM_PRESETS["balanced_8k"]["repeat_penalty"],
    "strip_think_tags": True,
    "timeout_seconds": 180,
}

DEFAULT_WORLD_STATE: dict[str, Any] = {
    "timeline": "",
    "current_location": "",
    "character_states": [],
    "active_threads": [],
    "recent_facts": [],
}

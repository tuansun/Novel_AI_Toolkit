"""LLM configuration, provider/VRAM presets, and connection test routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.config import PROVIDER_PRESETS, VRAM_PRESETS
from backend.database import get_conn, get_llm_config_dict, save_llm_config_dict
from backend.llm_client import LLMClient
from backend.models import LLMConfig

router = APIRouter(prefix="/api/llm", tags=["llm"])
_client = LLMClient()


@router.get("/presets")
def get_presets() -> dict:
    return {
        "providers": list(PROVIDER_PRESETS.values()),
        "vram_presets": list(VRAM_PRESETS.values()),
    }


@router.get("/config")
def get_config() -> dict:
    with get_conn() as conn:
        return get_llm_config_dict(conn)


@router.put("/config")
def update_config(payload: LLMConfig) -> dict:
    data = payload.model_dump()
    with get_conn() as conn:
        return save_llm_config_dict(conn, data)


@router.post("/test")
async def test_llm_connection(payload: LLMConfig | None = None) -> dict:
    if payload is None:
        with get_conn() as conn:
            cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
    else:
        cfg = payload
    return await _client.test_connection(cfg)


@router.get("/models")
async def list_available_models() -> dict:
    with get_conn() as conn:
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
    try:
        models = await _client.list_models(cfg)
        return {"ok": True, "models": models}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

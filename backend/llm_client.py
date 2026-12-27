"""Async OpenAI-compatible client for LM Studio, Unsloth Studio, Ollama, and custom servers."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from backend.models import LLMConfig


def normalize_base_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if not clean:
        return "http://localhost:1234/v1"
    return clean


def build_headers(config: LLMConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = (config.api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def strip_think_blocks(text: str) -> str:
    """Remove <think>...</think> reasoning blocks emitted by local reasoning models."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    # Also remove unclosed trailing <think> tag if generation truncated mid-thought
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx]
    return cleaned.strip()


class ThinkTagFilter:
    """Incremental streaming filter that strips <think>...</think> blocks safely."""

    OPEN_TAG = "<think>"
    CLOSE_TAG = "</think>"

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.in_think = False
        self.buffer = ""

    def feed(self, chunk: str) -> str:
        if not self.enabled or not chunk:
            return chunk
        self.buffer += chunk
        output_parts: list[str] = []

        while self.buffer:
            lower = self.buffer.lower()
            if self.in_think:
                end_idx = lower.find(self.CLOSE_TAG)
                if end_idx != -1:
                    self.buffer = self.buffer[end_idx + len(self.CLOSE_TAG):]
                    self.in_think = False
                else:
                    # Keep only enough tail chars to match a split closing tag
                    keep = len(self.CLOSE_TAG) - 1
                    self.buffer = self.buffer[-keep:] if len(self.buffer) > keep else self.buffer
                    break
            else:
                start_idx = lower.find(self.OPEN_TAG)
                if start_idx != -1:
                    if start_idx > 0:
                        output_parts.append(self.buffer[:start_idx])
                    self.buffer = self.buffer[start_idx + len(self.OPEN_TAG):]
                    self.in_think = True
                else:
                    # Check if tail could be a partial prefix of "<think>"
                    hold = 0
                    max_check = min(len(self.OPEN_TAG) - 1, len(lower))
                    for k in range(max_check, 0, -1):
                        if lower.endswith(self.OPEN_TAG[:k]):
                            hold = k
                            break
                    if hold > 0:
                        output_parts.append(self.buffer[:-hold])
                        self.buffer = self.buffer[-hold:]
                    else:
                        output_parts.append(self.buffer)
                        self.buffer = ""
                    break

        return "".join(output_parts)

    def flush(self) -> str:
        if not self.enabled or self.in_think:
            self.buffer = ""
            return ""
        rem = self.buffer
        self.buffer = ""
        return rem


def extract_json_object(raw_text: str) -> Any:
    """Extract JSON object or array defensively from local LLM text."""
    text = strip_think_blocks(raw_text or "").strip()
    if not text:
        raise ValueError("LLM trả về nội dung rỗng.")

    # Prefer fenced ```json ... ``` blocks first
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    candidates: list[str] = []
    if fence_match:
        candidates.append(fence_match.group(1).strip())
    candidates.append(text)

    for candidate in candidates:
        parsed = _try_parse_json(candidate)
        if parsed is not None:
            return parsed

        # Try slicing outermost {...} or [...]
        for open_ch, close_ch in (("{", "}"), ("[", "]")):
            start = candidate.find(open_ch)
            end = candidate.rfind(close_ch)
            if start != -1 and end > start:
                snippet = candidate[start:end + 1]
                parsed = _try_parse_json(snippet)
                if parsed is not None:
                    return parsed

    raise ValueError("Không thể phân tích JSON từ phản hồi của LLM.")


def _try_parse_json(text: str) -> Any | None:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Remove trailing commas before } or ]
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def _friendly_http_error(exc: Exception, base_url: str) -> str:
    if isinstance(exc, httpx.ConnectError):
        return (
            f"Không thể kết nối tới {base_url}. "
            "Hãy kiểm tra xem LM Studio / Unsloth Studio / Ollama đã bật Local Server chưa."
        )
    if isinstance(exc, httpx.TimeoutException):
        return (
            f"Hết thời gian chờ phản hồi từ {base_url}. "
            "Model có thể đang nạp hoặc quá tải VRAM/RAM."
        )
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        body = exc.response.text[:300]
        if status in (401, 403):
            return f"Lỗi xác thực ({status}): Hãy kiểm tra API Key (VD: sk-unsloth-... cho Unsloth Studio)."
        if status == 404:
            return f"Không tìm thấy endpoint (404) tại {base_url}. Hãy đảm bảo Base URL có đuôi /v1."
        return f"Server LLM trả lỗi HTTP {status}: {body}"
    return f"Lỗi kết nối LLM: {exc}"


def _build_payload(
    config: LLMConfig,
    messages: list[dict[str, str]],
    *,
    stream: bool,
    temperature: float | None = None,
    max_tokens: int | None = None,
    include_repeat_penalty: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": config.model or "local-model",
        "messages": messages,
        "temperature": config.temperature if temperature is None else temperature,
        "top_p": config.top_p,
        "max_tokens": config.max_output_tokens if max_tokens is None else max_tokens,
        "stream": stream,
    }
    if include_repeat_penalty and config.repeat_penalty > 1.0:
        payload["repeat_penalty"] = config.repeat_penalty
    return payload


def _should_retry_without_repeat_penalty(status_code: int, body_text: str) -> bool:
    if status_code not in (400, 422):
        return False
    lower = (body_text or "").lower()
    return "repeat_penalty" in lower or "unknown" in lower or "extra" in lower or "unrecognized" in lower


class LLMClient:
    """Stateless async helper wrapping OpenAI-compatible local inference APIs."""

    async def list_models(self, config: LLMConfig, timeout: float = 8.0) -> list[str]:
        base_url = normalize_base_url(config.base_url)
        url = f"{base_url}/models"
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url, headers=build_headers(config))
            resp.raise_for_status()
            data = resp.json()

        models: list[str] = []
        items = data.get("data", []) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                models.append(str(item["id"]))
            elif isinstance(item, str):
                models.append(item)
        return models

    async def test_connection(self, config: LLMConfig) -> dict[str, Any]:
        base_url = normalize_base_url(config.base_url)
        try:
            models = await self.list_models(config, timeout=8.0)
            if not models:
                return {
                    "ok": True,
                    "base_url": base_url,
                    "models": [],
                    "message": "Đã kết nối server nhưng chưa có model nào đang nạp trong VRAM/RAM.",
                }
            return {
                "ok": True,
                "base_url": base_url,
                "models": models,
                "message": f"Kết nối thành công! Phát hiện {len(models)} model sẵn sàng.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "base_url": base_url,
                "models": [],
                "message": _friendly_http_error(exc, base_url),
            }

    async def complete(
        self,
        config: LLMConfig,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        base_url = normalize_base_url(config.base_url)
        url = f"{base_url}/chat/completions"
        headers = build_headers(config)
        timeout = httpx.Timeout(float(config.timeout_seconds), connect=10.0)

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                payload = _build_payload(
                    config,
                    messages,
                    stream=False,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    include_repeat_penalty=True,
                )
                resp = await client.post(url, headers=headers, json=payload)
                if _should_retry_without_repeat_penalty(resp.status_code, resp.text):
                    payload = _build_payload(
                        config,
                        messages,
                        stream=False,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        include_repeat_penalty=False,
                    )
                    resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise RuntimeError(_friendly_http_error(exc, base_url)) from exc

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Server LLM không trả về choices nào.")
        content = choices[0].get("message", {}).get("content", "") or ""
        return strip_think_blocks(content) if config.strip_think_tags else content

    async def stream_chat(
        self,
        config: LLMConfig,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        base_url = normalize_base_url(config.base_url)
        url = f"{base_url}/chat/completions"
        headers = build_headers(config)
        timeout = httpx.Timeout(float(config.timeout_seconds), connect=10.0)
        think_filter = ThinkTagFilter(enabled=config.strip_think_tags)

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                for include_rp in (True, False):
                    payload = _build_payload(
                        config,
                        messages,
                        stream=True,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        include_repeat_penalty=include_rp,
                    )
                    async with client.stream("POST", url, headers=headers, json=payload) as resp:
                        if include_rp and resp.status_code in (400, 422):
                            body_bytes = await resp.aread()
                            if _should_retry_without_repeat_penalty(
                                resp.status_code, body_bytes.decode("utf-8", errors="ignore")
                            ):
                                continue
                            resp.raise_for_status()
                        resp.raise_for_status()

                        async for line in resp.aiter_lines():
                            stripped = line.strip()
                            if not stripped or not stripped.startswith("data:"):
                                continue
                            data_str = stripped[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                event = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            choices = event.get("choices") or []
                            if not choices:
                                continue
                            delta = choices[0].get("delta", {}).get("content")
                            if not delta:
                                # Fallback for servers sending full chunk text
                                delta = choices[0].get("text")
                            if delta:
                                filtered = think_filter.feed(delta)
                                if filtered:
                                    yield filtered

                        tail = think_filter.flush()
                        if tail:
                            yield tail
                        return
        except Exception as exc:
            raise RuntimeError(_friendly_http_error(exc, base_url)) from exc

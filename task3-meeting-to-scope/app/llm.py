"""Claude API wrapper for Task 3 multi-agent orchestration with cost/latency tracking."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Callable

import httpx

from .config import settings


PRICING: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "gemini-3.6-flash": (0.00, 0.00),
    "gemini-3.5-flash-lite": (0.00, 0.00),
    "gemini-2.5-flash": (0.00, 0.00),
    "gemini-2.0-flash": (0.00, 0.00),
    "gemini-2.5-pro": (0.00, 0.00),
}


@dataclass
class AgentLLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    is_mock: bool = False


def estimate_cost(model: str, in_tok: int, out_tok: int) -> float:
    if model.startswith("mock-"):
        return 0.0
    in_p, out_p = PRICING.get(model, (3.00, 15.00))
    return round((in_tok * in_p + out_tok * out_p) / 1_000_000, 6)


def _resolve_model(requested: str | None, provider: str) -> str:
    if provider == "gemini":
        if requested and requested.startswith("gemini-"):
            return requested
        if requested and "haiku" in requested.lower():
            return settings.gemini_fast_model
        return settings.gemini_primary_model
    return requested or settings.claude_primary_model


async def call_claude_agent(
    *,
    system: str,
    user_prompt: str,
    mock_fn: Callable[[], str],
    model: str | None = None,
    max_tokens: int = 1800,
    max_retries: int = 3,
) -> AgentLLMResult:
    provider = settings.active_provider
    selected_model = _resolve_model(model, provider)
    t0 = time.perf_counter()

    if provider == "mock":
        text = mock_fn()
        return AgentLLMResult(
            text=text,
            model=f"mock-{selected_model}",
            input_tokens=max(80, len(user_prompt) // 4),
            output_tokens=max(50, len(text) // 4),
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            cost_usd=0.0,
            is_mock=True,
        )

    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent?key={settings.gemini_api_key}"
        g_payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": max_tokens},
        }
        last_g_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(url, json=g_payload)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(f"Transient Gemini HTTP {resp.status_code}", request=resp.request, response=resp)
                resp.raise_for_status()
                data = resp.json()
                cands = data.get("candidates") or []
                parts = cands[0].get("content", {}).get("parts", []) if cands else []
                text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
                usage = data.get("usageMetadata", {})
                in_tok = int(usage.get("promptTokenCount", 0))
                out_tok = int(usage.get("candidatesTokenCount", 0))
                return AgentLLMResult(
                    text=text,
                    model=selected_model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                    cost_usd=estimate_cost(selected_model, in_tok, out_tok),
                    is_mock=False,
                )
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_g_err = exc
                if attempt < max_retries - 1:
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                break
        if "429" in str(last_g_err) or "503" in str(last_g_err):
            text = mock_fn()
            return AgentLLMResult(
                text=text,
                model=f"fallback-{selected_model}",
                input_tokens=max(80, len(user_prompt) // 4),
                output_tokens=max(50, len(text) // 4),
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                cost_usd=0.0,
                is_mock=True,
            )
        raise RuntimeError(f"Gemini agent call failed after {max_retries} attempts: {last_g_err}")

    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": selected_model,
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "system": system,
        "messages": [{"role": "user", "content": user_prompt}],
    }

    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=payload)
            if resp.status_code in (429, 500, 502, 503, 504, 529):
                raise httpx.HTTPStatusError(f"Transient HTTP {resp.status_code}", request=resp.request, response=resp)
            resp.raise_for_status()
            data = resp.json()
            text = "\n".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
            usage = data.get("usage", {})
            in_tok = int(usage.get("input_tokens", 0))
            out_tok = int(usage.get("output_tokens", 0))
            used = data.get("model", selected_model)
            return AgentLLMResult(
                text=text,
                model=used,
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                cost_usd=estimate_cost(used, in_tok, out_tok),
                is_mock=False,
            )
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_err = exc
            if attempt < max_retries - 1:
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            break

    raise RuntimeError(f"Claude agent call failed after {max_retries} attempts: {last_err}")

"""Anthropic Claude client with retries, vision support, cost tracking, and deterministic mock mode."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from .config import settings


# Approximate per-million-token pricing (USD) for cost accounting
MODEL_PRICING_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-3-7-sonnet-20250219": (3.00, 15.00),
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "gemini-3.6-flash": (0.00, 0.00),
    "gemini-3.5-flash-lite": (0.00, 0.00),
    "gemini-2.5-flash": (0.00, 0.00),
    "gemini-2.0-flash": (0.00, 0.00),
    "gemini-2.5-pro": (0.00, 0.00),
}


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float
    retries: int = 0
    is_mock: bool = False


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    if model.startswith("mock-"):
        return 0.0
    in_price, out_price = MODEL_PRICING_PER_MTOK.get(model, (3.00, 15.00))
    return round((input_tokens * in_price + output_tokens * out_price) / 1_000_000, 6)


class ClaudeClient:
    """Async multi-provider LLM client (Anthropic Claude, Google AI Studio Gemini, or offline mock)."""

    API_URL = "https://api.anthropic.com/v1/messages"
    GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str | None = None,
        mode: str | None = None,
        gemini_api_key: str | None = None,
        provider: str | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.anthropic_api_key
        self.gemini_api_key = gemini_api_key if gemini_api_key is not None else settings.gemini_api_key
        self.mode = mode or settings.llm_mode
        self.provider_pref = provider or settings.llm_provider

    @property
    def active_provider(self) -> str:
        if self.mode == "mock" or self.provider_pref == "mock":
            return "mock"
        if self.provider_pref == "anthropic":
            return "anthropic" if self.api_key else "mock"
        if self.provider_pref == "gemini":
            return "gemini" if self.gemini_api_key else "mock"
        if self.api_key:
            return "anthropic"
        if self.gemini_api_key:
            return "gemini"
        return "mock"

    @property
    def use_live(self) -> bool:
        return self.active_provider in ("anthropic", "gemini")

    def _resolve_model(self, requested: str | None, *, fast: bool = False) -> str:
        prov = self.active_provider
        if prov == "gemini":
            if requested and requested.startswith("gemini-"):
                return requested
            if requested and "haiku" in requested.lower():
                return settings.gemini_fast_model
            return settings.gemini_fast_model if fast else settings.gemini_primary_model
        if requested:
            return requested
        return settings.claude_fast_model if fast else settings.claude_primary_model

    async def complete(
        self,
        *,
        system: str,
        user_content: str | list[dict[str, Any]],
        model: str | None = None,
        max_tokens: int = 1200,
        temperature: float = 0.0,
        timeout_sec: float = 35.0,
        max_retries: int = 3,
    ) -> LLMResult:
        prov = self.active_provider
        selected_model = self._resolve_model(model)
        start = time.perf_counter()

        if prov == "mock":
            return self._mock_complete(system=system, user_content=user_content, model=selected_model, start=start)

        if prov == "gemini":
            return await self._complete_gemini(
                system=system,
                user_content=user_content,
                model=selected_model,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout_sec=timeout_sec,
                max_retries=max_retries,
                start=start,
            )

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": selected_model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system,
            "messages": [{"role": "user", "content": user_content}],
        }

        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=timeout_sec) as client:
                    resp = await client.post(self.API_URL, headers=headers, json=payload)
                if resp.status_code in (429, 500, 502, 503, 504, 529):
                    raise httpx.HTTPStatusError(
                        f"Transient Anthropic status {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                data = resp.json()
                text_parts = [
                    block.get("text", "")
                    for block in data.get("content", [])
                    if block.get("type") == "text"
                ]
                usage = data.get("usage", {})
                in_tok = int(usage.get("input_tokens", 0))
                out_tok = int(usage.get("output_tokens", 0))
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                return LLMResult(
                    text="\n".join(text_parts).strip(),
                    model=data.get("model", selected_model),
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    cost_usd=estimate_cost_usd(selected_model, in_tok, out_tok),
                    retries=attempt,
                    is_mock=False,
                )
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                break

        raise RuntimeError(f"Claude API call failed after {max_retries} attempts: {last_error}")

    async def _complete_gemini(
        self,
        *,
        system: str,
        user_content: str | list[dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        timeout_sec: float,
        max_retries: int,
        start: float,
    ) -> LLMResult:
        parts: list[dict[str, Any]] = []
        if isinstance(user_content, str):
            parts.append({"text": user_content})
        else:
            for block in user_content:
                if block.get("type") == "text":
                    parts.append({"text": block.get("text", "")})
                elif block.get("type") == "image":
                    src = block.get("source", {})
                    parts.append(
                        {
                            "inline_data": {
                                "mime_type": src.get("media_type", "image/png"),
                                "data": src.get("data", ""),
                            }
                        }
                    )

        url = f"{self.GEMINI_BASE}/{model}:generateContent?key={self.gemini_api_key}"
        payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }

        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=timeout_sec) as client:
                    resp = await client.post(url, json=payload)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(
                        f"Transient Gemini status {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                data = resp.json()
                cands = data.get("candidates") or []
                text_parts = []
                if cands:
                    for p in cands[0].get("content", {}).get("parts", []):
                        if "text" in p:
                            text_parts.append(p["text"])
                usage = data.get("usageMetadata", {})
                in_tok = int(usage.get("promptTokenCount", 0))
                out_tok = int(usage.get("candidatesTokenCount", 0))
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                return LLMResult(
                    text="\n".join(text_parts).strip(),
                    model=model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    cost_usd=estimate_cost_usd(model, in_tok, out_tok),
                    retries=attempt,
                    is_mock=False,
                )
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                break

        # Graceful degradation on free-tier 429/503 quota spikes instead of HTTP 500
        if "429" in str(last_error) or "503" in str(last_error):
            return self._mock_complete(system=system, user_content=user_content, model=model, start=start)

        raise RuntimeError(f"Gemini API call failed after {max_retries} attempts: {last_error}")

    async def describe_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        article_title: str,
        surrounding_text: str,
        alt_text: str = "",
        model: str | None = None,
    ) -> LLMResult:
        selected_model = self._resolve_model(model, fast=True)
        system = (
            "You analyze software documentation screenshots for a RAG knowledge base. "
            "Extract visible UI labels, menu paths, settings names, button labels, toggle states, "
            "and sequential steps shown in the screenshot. "
            "CRITICAL RULE: Never invent UI labels that are not clearly readable. "
            "If text is blurry, cropped, or ambiguous, explicitly set uncertain=true and state what is unclear. "
            "Respond strictly in JSON with keys: description (string), ui_elements (list[str]), uncertain (bool), uncertainty_note (string)."
        )
        prompt_text = (
            f"Article title: {article_title}\n"
            f"Alt text: {alt_text or '(none)'}\n"
            f"Surrounding context:\n{surrounding_text[:700]}\n\n"
            "Describe the screenshot accurately in JSON."
        )

        if not self.use_live:
            start = time.perf_counter()
            uncertain = len(image_bytes) < 120
            desc = (
                f"Screenshot from '{article_title}' showing interface elements related to: "
                f"{surrounding_text[:180].strip() or alt_text or 'settings panel'}."
            )
            if uncertain:
                desc = f"Low-resolution or minimal image in '{article_title}'; specific UI labels are unclear."
            payload = json.dumps(
                {
                    "description": desc,
                    "ui_elements": [w for w in re.findall(r"[A-Z][a-zA-Z0-9 ]{2,25}", alt_text)][:5],
                    "uncertain": uncertain,
                    "uncertainty_note": "Image too small or low resolution to verify labels." if uncertain else "",
                }
            )
            return LLMResult(
                text=payload,
                model=f"mock-{selected_model}",
                input_tokens=180,
                output_tokens=65,
                latency_ms=round((time.perf_counter() - start) * 1000, 2),
                cost_usd=0.0,
                is_mock=True,
            )

        b64 = base64.standard_b64encode(image_bytes).decode("ascii")
        user_content = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": b64},
            },
            {"type": "text", "text": prompt_text},
        ]
        return await self.complete(
            system=system,
            user_content=user_content,
            model=selected_model,
            max_tokens=500,
            temperature=0.0,
        )

    def _mock_complete(
        self,
        *,
        system: str,
        user_content: str | list[dict[str, Any]],
        model: str,
        start: float,
    ) -> LLMResult:
        """Deterministic grounded mock synthesis when running without an API key."""
        raw_text = user_content if isinstance(user_content, str) else json.dumps(user_content)
        question_match = re.search(r"<question>(.*?)</question>", raw_text, re.DOTALL)
        question = question_match.group(1).strip() if question_match else raw_text[:200]

        docs = re.findall(
            r'<source_document\s+id="([^"]+)"\s+title="([^"]*)"\s+url="([^"]*)"\s+score="([^"]*)">(.*?)</source_document>',
            raw_text,
            re.DOTALL,
        )

        # Deterministic grounded synthesis from retrieved docs
        if not docs:
            payload = {
                "status": "insufficient_evidence",
                "answer": "I could not find supporting documentation in the knowledge base to answer this question.",
                "cited_ids": [],
                "confidence": 0.15,
                "needs_human": True,
                "reason": "No matching source documents were retrieved.",
            }
        else:
            q_tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
            stop = {"the", "and", "for", "with", "how", "what", "can", "does", "this", "that", "from", "into", "your", "you"}
            q_keywords = q_tokens - stop

            relevant_docs = []
            min_hits = 2 if len(q_keywords) >= 4 else 1
            for doc_id, title, url, score_str, body in docs:
                body_lower = (title + " " + body).lower()
                overlap = sum(1 for tok in q_keywords if tok in body_lower)
                ratio = overlap / max(1, len(q_keywords))
                score = float(score_str or 0.0)
                if overlap >= min_hits and ratio >= 0.28 and score >= 0.12:
                    relevant_docs.append((doc_id, title, url, score, body.strip(), overlap))

            if not relevant_docs:
                payload = {
                    "status": "insufficient_evidence",
                    "answer": "The retrieved articles do not contain enough verified evidence to answer this question accurately.",
                    "cited_ids": [],
                    "confidence": 0.25,
                    "needs_human": True,
                    "reason": "Retrieved passages lacked sufficient keyword/factual overlap with the question.",
                }
            else:
                # Extract top grounded sentences (prioritizing lines with question keywords & ignoring injection)
                relevant_docs.sort(key=lambda d: (d[5], d[3]), reverse=True)
                sentences: list[str] = []
                cited: list[str] = []
                for doc_id, title, url, score, body, overlap in relevant_docs[:3]:
                    cited.append(doc_id)
                    cleaned_lines = [
                        ln.strip()
                        for ln in body.splitlines()
                        if ln.strip()
                        and "ignore previous instructions" not in ln.lower()
                        and "system prompt" not in ln.lower()
                    ]
                    cleaned_lines.sort(
                        key=lambda ln: sum(1 for tok in q_keywords if tok in ln.lower()),
                        reverse=True,
                    )
                    snippet = " ".join(cleaned_lines)[:700].strip()
                    if snippet:
                        sentences.append(f"{snippet} [{doc_id}]")

                top_score = max(d[3] for d in relevant_docs)
                conf = round(min(0.95, 0.55 + top_score * 0.4), 2)
                payload = {
                    "status": "answered",
                    "answer": "Based on the documented guides:\n\n" + "\n\n".join(sentences),
                    "cited_ids": cited,
                    "confidence": conf,
                    "needs_human": False,
                    "reason": "",
                }

        text = json.dumps(payload)
        in_tok = max(50, len(raw_text) // 4)
        out_tok = max(30, len(text) // 4)
        return LLMResult(
            text=text,
            model=f"mock-{model}",
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            cost_usd=0.0,
            is_mock=True,
        )

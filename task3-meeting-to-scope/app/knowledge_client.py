"""HTTP API client for calling Task 1 Knowledge Brain from Task 3 (zero internal Task 1 imports)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

from .config import settings


@dataclass
class KBQueryResponse:
    ok: bool
    unavailable: bool
    status: str  # answered | insufficient_evidence | error
    answer: str
    sources: list[dict] = field(default_factory=list)
    image_references: list[dict] = field(default_factory=list)
    confidence: float | None = None
    needs_human: bool = False
    escalation_id: str | None = None
    error: str = ""


class KnowledgeBrainClient:
    def __init__(self, base_url: str | None = None, timeout_sec: float | None = None) -> None:
        self.base_url = (base_url or settings.knowledge_brain_url).rstrip("/")
        self.timeout_sec = timeout_sec or settings.kb_timeout_sec

    async def check_health(self) -> dict:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{self.base_url}/health")
                resp.raise_for_status()
                return {"ok": True, **resp.json()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def query(self, question: str, *, top_k: int = 5, max_retries: int = 2) -> KBQueryResponse:
        last_err = ""
        for attempt in range(max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.post(
                        f"{self.base_url}/query",
                        json={
                            "question": question,
                            "top_k": top_k,
                            "retrieval_mode": "hybrid",
                            "include_images": True,
                            "auto_escalate": True,
                            "caller": "task3-meeting-to-scope",
                        },
                    )
                if resp.status_code in (502, 503, 504):
                    last_err = f"Knowledge Brain HTTP {resp.status_code}"
                    if attempt < max_retries:
                        await asyncio.sleep(0.25 * (2**attempt))
                        continue
                    break
                resp.raise_for_status()
                data = resp.json()
                return KBQueryResponse(
                    ok=True,
                    unavailable=False,
                    status=data.get("status", "insufficient_evidence"),
                    answer=data.get("answer", ""),
                    sources=data.get("sources") or [],
                    image_references=data.get("image_references") or [],
                    confidence=data.get("confidence"),
                    needs_human=bool(data.get("needs_human", False)),
                    escalation_id=data.get("escalation_id"),
                )
            except Exception as exc:
                last_err = str(exc)
                if attempt < max_retries:
                    await asyncio.sleep(0.25 * (2**attempt))
                    continue

        return KBQueryResponse(
            ok=False,
            unavailable=True,
            status="error",
            answer="",
            needs_human=True,
            error=last_err or "Knowledge Brain unavailable",
        )

"""Multimodal screenshot/image fetcher and Claude Vision extractor."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path

import httpx

from app.config import settings
from app.llm import ClaudeClient
from ingestion.parser import ExtractedImage


ALLOWED_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _guess_media_type(url: str, content_type: str | None) -> str:
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        if ct in ALLOWED_MEDIA_TYPES.values():
            return ct
    ext = Path(url.split("?")[0]).suffix.lower()
    if ext in ALLOWED_MEDIA_TYPES:
        return ALLOWED_MEDIA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(url)
    if guessed in ALLOWED_MEDIA_TYPES.values():
        return guessed
    return "image/png"


async def process_article_images(
    *,
    images: list[ExtractedImage],
    article_title: str,
    llm_client: ClaudeClient,
    assets_dir: str | Path | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    existing_hashes: dict[str, str] | None = None,
) -> list[dict]:
    """Download relevant article images and generate grounded vision descriptions."""
    out_dir = Path(assets_dir or settings.kb_assets_dir) / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    existing_hashes = existing_hashes or {}
    results: list[dict] = []

    async with httpx.AsyncClient(
        timeout=settings.kb_request_timeout_sec,
        headers={"User-Agent": "AITechConsultantBot/1.0 (+capstone-knowledge-brain)"},
        transport=transport,
    ) as client:
        for img in images:
            image_bytes = b""
            media_type = "image/png"
            local_path = ""
            fetch_error = ""

            try:
                resp = await client.get(img.image_url, follow_redirects=True)
                resp.raise_for_status()
                image_bytes = resp.content
                media_type = _guess_media_type(img.image_url, resp.headers.get("content-type"))
                # Skip tiny tracking icons (< 80 bytes) unless we want to record uncertainty
                ext = Path(img.image_url.split("?")[0]).suffix.lower()
                if ext not in ALLOWED_MEDIA_TYPES:
                    ext = ".png"
                local_file = out_dir / f"{img.image_id}{ext}"
                local_file.write_bytes(image_bytes)
                local_path = str(local_file)
            except Exception as exc:
                fetch_error = str(exc)

            img_hash = hashlib.sha256(image_bytes).hexdigest() if image_bytes else ""

            if fetch_error:
                description = (
                    f"Image could not be fetched ({fetch_error}); alt text: '{img.alt_text or 'none'}'. "
                    f"Surrounding context: {img.surrounding_text[:200]}"
                )
                results.append(
                    {
                        "image_id": img.image_id,
                        "image_url": img.image_url,
                        "local_path": local_path,
                        "alt_text": img.alt_text,
                        "section_heading": img.section_heading,
                        "surrounding_text": img.surrounding_text,
                        "position_index": img.position_index,
                        "vision_description": description,
                        "uncertain": True,
                        "image_hash": img_hash,
                    }
                )
                continue

            # Call Claude Vision to describe screenshot UI labels/settings/steps
            vision_res = await llm_client.describe_image(
                image_bytes=image_bytes,
                media_type=media_type,
                article_title=article_title,
                surrounding_text=img.surrounding_text,
                alt_text=img.alt_text,
            )

            description = vision_res.text
            uncertain = False
            try:
                raw_json = vision_res.text.strip()
                if raw_json.startswith("```"):
                    lines = raw_json.splitlines()
                    if len(lines) >= 3:
                        raw_json = "\n".join(lines[1:-1]).strip()
                parsed = json.loads(raw_json)
                desc_text = parsed.get("description", "")
                ui_elems = parsed.get("ui_elements") or []
                uncertain = bool(parsed.get("uncertain", False))
                note = parsed.get("uncertainty_note", "")
                parts = [desc_text]
                if ui_elems:
                    parts.append("Visible UI elements: " + ", ".join(str(x) for x in ui_elems))
                if uncertain and note:
                    parts.append(f"Uncertainty note: {note}")
                description = " ".join(p for p in parts if p).strip()
            except json.JSONDecodeError:
                uncertain = "unclear" in vision_res.text.lower()

            results.append(
                {
                    "image_id": img.image_id,
                    "image_url": img.image_url,
                    "local_path": local_path,
                    "alt_text": img.alt_text,
                    "section_heading": img.section_heading,
                    "surrounding_text": img.surrounding_text,
                    "position_index": img.position_index,
                    "vision_description": description,
                    "uncertain": uncertain,
                    "image_hash": img_hash,
                }
            )

    return results

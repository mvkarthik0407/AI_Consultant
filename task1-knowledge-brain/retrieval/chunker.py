"""Document chunking strategies preserving headings, tables, prerequisites, and image links."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.config import settings
from ingestion.parser import ParsedArticle


@dataclass
class TextChunk:
    chunk_id: str
    article_id: str
    article_title: str
    url: str
    section_heading: str
    chunk_index: int
    content: str
    chunk_type: str = "text"  # text | image_context
    image_ids: list[str] = field(default_factory=list)


def _render_block(blk: dict) -> list[str]:
    btype = blk["type"]
    if btype == "paragraph":
        return [blk["text"]]
    if btype == "ordered_list":
        return [f"{i}. {item}" for i, item in enumerate(blk["items"], 1)]
    if btype == "bullet_list":
        return [f"- {item}" for item in blk["items"]]
    if btype == "table":
        lines = []
        if blk.get("headers"):
            lines.append("| " + " | ".join(blk["headers"]) + " |")
        for row in blk.get("rows", []):
            lines.append("| " + " | ".join(row) + " |")
        return lines
    if btype == "image":
        alt = blk.get("alt_text") or "screenshot"
        return [f"[Screenshot {blk['image_id']}: {alt}]"]
    return []


def chunk_article(
    article: ParsedArticle,
    *,
    image_records: list[dict] | None = None,
    strategy: Literal["heading_aware", "fixed_window"] = "heading_aware",
    max_chars: int | None = None,
    overlap_chars: int | None = None,
) -> list[TextChunk]:
    """Split a parsed article into retrieval chunks plus image-description context chunks."""
    max_chars = max_chars or settings.kb_chunk_max_chars
    overlap_chars = overlap_chars or settings.kb_chunk_overlap_chars
    chunks: list[TextChunk] = []
    chunk_idx = 0

    if strategy == "fixed_window":
        text = article.raw_text
        start = 0
        step = max(200, max_chars - overlap_chars)
        while start < len(text):
            piece = text[start : start + max_chars].strip()
            if piece:
                img_ids = [
                    img.image_id for img in article.images if img.image_id in piece
                ]
                chunks.append(
                    TextChunk(
                        chunk_id=f"{article.article_id}_fw_{chunk_idx}",
                        article_id=article.article_id,
                        article_title=article.title,
                        url=article.url,
                        section_heading=article.title,
                        chunk_index=chunk_idx,
                        content=f"Article: {article.title}\n\n{piece}",
                        chunk_type="text",
                        image_ids=img_ids,
                    )
                )
                chunk_idx += 1
            start += step
    else:
        # Heading-aware chunking: keep section headings, prerequisites, and table headers intact
        for sec in article.sections:
            sec_header = f"Article: {article.title} | Section: {sec.heading}"
            buffer_lines: list[str] = []
            buffer_imgs: list[str] = []
            current_table_header: str | None = None

            def _flush(overlap_tail: str = "") -> None:
                nonlocal chunk_idx, buffer_lines, buffer_imgs
                body = "\n".join(buffer_lines).strip()
                if not body:
                    return
                chunks.append(
                    TextChunk(
                        chunk_id=f"{article.article_id}_c_{chunk_idx}",
                        article_id=article.article_id,
                        article_title=article.title,
                        url=article.url,
                        section_heading=sec.heading,
                        chunk_index=chunk_idx,
                        content=f"{sec_header}\n\n{body}",
                        chunk_type="text",
                        image_ids=list(dict.fromkeys(buffer_imgs)),
                    )
                )
                chunk_idx += 1
                buffer_lines = [overlap_tail] if overlap_tail else []
                buffer_imgs = []

            for blk in sec.blocks:
                lines = _render_block(blk)
                if not lines:
                    continue
                if blk["type"] == "image":
                    buffer_imgs.append(blk["image_id"])

                if blk["type"] == "table" and blk.get("headers"):
                    current_table_header = "| " + " | ".join(blk["headers"]) + " |"
                else:
                    current_table_header = None

                for line in lines:
                    projected_len = sum(len(x) + 1 for x in buffer_lines) + len(line)
                    if buffer_lines and projected_len > max_chars:
                        tail = ""
                        if overlap_chars > 0:
                            joined = " ".join(buffer_lines)
                            tail = joined[-overlap_chars:].strip()
                        _flush(overlap_tail=tail)
                        if current_table_header and line != current_table_header:
                            buffer_lines.append(current_table_header)
                    buffer_lines.append(line)

            _flush()

    # Add dedicated searchable image-context chunks so screenshot-only answers are retrievable
    for img in image_records or []:
        desc = (img.get("vision_description") or "").strip()
        if not desc:
            continue
        sec_head = img.get("section_heading") or article.title
        surr = (img.get("surrounding_text") or "").strip()
        uncertainty_tag = " [UNCERTAIN_SCREENSHOT]" if img.get("uncertain") else ""
        content = (
            f"Article: {article.title} | Section: {sec_head} | Screenshot Evidence{uncertainty_tag}\n"
            f"Screenshot URL: {img['image_url']}\n"
            f"Alt text: {img.get('alt_text') or 'N/A'}\n"
            f"Visual details: {desc}\n"
            f"Surrounding context: {surr}"
        ).strip()
        chunks.append(
            TextChunk(
                chunk_id=f"{article.article_id}_img_{img['image_id']}",
                article_id=article.article_id,
                article_title=article.title,
                url=article.url,
                section_heading=sec_head,
                chunk_index=chunk_idx,
                content=content,
                chunk_type="image_context",
                image_ids=[img["image_id"]],
            )
        )
        chunk_idx += 1

    return chunks

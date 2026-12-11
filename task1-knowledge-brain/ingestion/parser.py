"""Clean HTML article parser preserving headings, tables, lists, and image context."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from lxml import html as lxml_html


NOISE_XPATHS = [
    ".//script",
    ".//style",
    ".//noscript",
    ".//svg",
    ".//nav",
    ".//header",
    ".//footer",
    ".//aside",
    ".//*[contains(@class, 'breadcrumb')]",
    ".//*[contains(@class, 'sidebar')]",
    ".//*[contains(@class, 'related-articles')]",
    ".//*[contains(@class, 'feedback')]",
    ".//*[contains(@class, 'advertisement')]",
    ".//*[contains(@class, 'cookie')]",
]

MAIN_CONTENT_SELECTORS = [
    ".//article",
    ".//main",
    ".//*[@id='article-body']",
    ".//*[contains(@class, 'article-body')]",
    ".//*[contains(@class, 'solution-article')]",
    ".//*[contains(@class, 'kb-article')]",
    ".//*[@role='main']",
]


@dataclass
class ExtractedImage:
    image_id: str
    image_url: str
    alt_text: str
    section_heading: str
    surrounding_text: str
    position_index: int


@dataclass
class ExtractedSection:
    heading: str
    level: int
    blocks: list[dict] = field(default_factory=list)


@dataclass
class ParsedArticle:
    article_id: str
    url: str
    title: str
    raw_text: str
    sections: list[ExtractedSection]
    images: list[ExtractedImage]
    last_modified: str
    content_hash: str


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def make_article_id(url: str) -> str:
    return "art_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def make_image_id(article_url: str, image_url: str, position: int) -> str:
    key = f"{article_url}|{image_url}|{position}"
    return "img_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _extract_table_markdown(table_el: lxml_html.HtmlElement) -> dict | None:
    rows: list[list[str]] = []
    headers: list[str] = []

    thead_trs = table_el.xpath(".//thead//tr")
    thead_set = set(thead_trs)
    if thead_trs:
        headers = [_clean_ws(c.text_content()) for c in thead_trs[0].xpath("./th|./td")]

    for tr in table_el.xpath(".//tr"):
        if tr in thead_set:
            continue
        cells = [_clean_ws(c.text_content()) for c in tr.xpath("./th|./td")]
        if not any(cells):
            continue
        if not headers and tr.xpath("./th") and not rows:
            headers = cells
        else:
            rows.append(cells)

    if not headers and rows:
        headers = rows.pop(0)
    if not headers and not rows:
        return None
    return {"type": "table", "headers": headers, "rows": rows}


def parse_article_html(html_content: str, url: str, last_modified: str = "") -> ParsedArticle:
    """Parse raw HTML into a normalized article with sections, tables, lists, and image contexts."""
    doc = lxml_html.fromstring(html_content)

    # Extract title before stripping header elements if needed
    h1_els = doc.xpath(".//h1")
    title = _clean_ws(h1_els[0].text_content()) if h1_els else ""
    if not title:
        title_els = doc.xpath(".//title")
        title = _clean_ws(title_els[0].text_content()) if title_els else url

    # Pick main container before noise removal
    main_container = None
    for xp in MAIN_CONTENT_SELECTORS:
        found = doc.xpath(xp)
        if found:
            main_container = found[0]
            break
    if main_container is None:
        body_els = doc.xpath(".//body")
        main_container = body_els[0] if body_els else doc

    # Strip boilerplate / navigation / ads
    for xp in NOISE_XPATHS:
        for el in main_container.xpath(xp):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)

    sections: list[ExtractedSection] = []
    current_section = ExtractedSection(heading=title or "Overview", level=1)
    images: list[ExtractedImage] = []
    recent_texts: list[str] = []
    image_pos = 0
    def _record_image(img_el: lxml_html.HtmlElement) -> None:
        nonlocal image_pos
        src = (
            img_el.get("src")
            or img_el.get("data-src")
            or img_el.get("data-original")
            or ""
        ).strip()
        if not src or src.startswith("data:image/svg"):
            return
        abs_url = urljoin(url, src)
        lower_url = abs_url.lower()
        if any(skip in lower_url for skip in ("pixel", "spacer", "avatar", "emoji", "favicon")):
            return
        alt = _clean_ws(img_el.get("alt") or "")
        parent_text = _clean_ws(img_el.getparent().text_content()) if img_el.getparent() is not None else ""
        context_parts = [t for t in recent_texts[-2:] if t]
        if parent_text and parent_text not in context_parts:
            context_parts.append(parent_text)
        surrounding = " | ".join(context_parts)[:600]
        img_id = make_image_id(url, abs_url, image_pos)
        images.append(
            ExtractedImage(
                image_id=img_id,
                image_url=abs_url,
                alt_text=alt,
                section_heading=current_section.heading,
                surrounding_text=surrounding,
                position_index=image_pos,
            )
        )
        current_section.blocks.append(
            {
                "type": "image",
                "image_id": img_id,
                "image_url": abs_url,
                "alt_text": alt,
            }
        )
        image_pos += 1

    def _walk(node: lxml_html.HtmlElement) -> None:
        nonlocal current_section
        tag = node.tag.lower() if isinstance(node.tag, str) else ""

        if tag in ("h1", "h2", "h3", "h4"):
            heading_text = _clean_ws(node.text_content())
            if heading_text:
                if not (tag == "h1" and heading_text == title and not current_section.blocks):
                    if current_section.blocks:
                        sections.append(current_section)
                    current_section = ExtractedSection(heading=heading_text, level=int(tag[1]))
                    recent_texts.append(heading_text)
            return

        if tag in ("p", "blockquote", "pre"):
            txt = _clean_ws(node.text_content())
            if txt:
                current_section.blocks.append({"type": "paragraph", "text": txt})
                recent_texts.append(txt)
            for img_el in node.xpath(".//img"):
                _record_image(img_el)
            return

        if tag in ("ul", "ol"):
            items = [_clean_ws(li.text_content()) for li in node.xpath("./li")]
            items = [i for i in items if i]
            if items:
                current_section.blocks.append(
                    {"type": "ordered_list" if tag == "ol" else "bullet_list", "items": items}
                )
                recent_texts.append(" ".join(items[:3]))
            return

        if tag == "table":
            tbl = _extract_table_markdown(node)
            if tbl:
                current_section.blocks.append(tbl)
                recent_texts.append(" ".join(tbl["headers"]))
            return

        if tag == "img":
            _record_image(node)
            return

        for child in node:
            _walk(child)

    _walk(main_container)

    if current_section.blocks or not sections:
        sections.append(current_section)

    # Render normalized plain text for hashing & inspection
    text_lines: list[str] = [f"# {title}"]
    for sec in sections:
        if sec.heading and sec.heading != title:
            text_lines.append(f"\n## {sec.heading}")
        for blk in sec.blocks:
            btype = blk["type"]
            if btype == "paragraph":
                text_lines.append(blk["text"])
            elif btype == "ordered_list":
                for idx, item in enumerate(blk["items"], 1):
                    text_lines.append(f"{idx}. {item}")
            elif btype == "bullet_list":
                for item in blk["items"]:
                    text_lines.append(f"- {item}")
            elif btype == "table":
                if blk["headers"]:
                    text_lines.append("| " + " | ".join(blk["headers"]) + " |")
                for row in blk["rows"]:
                    text_lines.append("| " + " | ".join(row) + " |")
            elif btype == "image":
                alt = blk.get("alt_text") or "screenshot"
                text_lines.append(f"[Image: {alt} ({blk['image_id']})]")

    raw_text = "\n".join(text_lines).strip()
    content_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()

    return ParsedArticle(
        article_id=make_article_id(url),
        url=url,
        title=title,
        raw_text=raw_text,
        sections=sections,
        images=images,
        last_modified=last_modified,
        content_hash=content_hash,
    )

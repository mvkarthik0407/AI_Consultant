"""Hybrid retrieval combining dense cosine similarity, SQLite FTS5 BM25, and RRF."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from app.db import Database
from .embeddings import EmbeddingEngine, cosine_similarity, loads_vec


@dataclass
class RetrievedChunk:
    chunk_id: str
    article_id: str
    article_title: str
    url: str
    section_heading: str
    content: str
    chunk_type: str
    image_ids: list[str]
    score: float
    semantic_score: float = 0.0
    keyword_score: float = 0.0


def _fts_query(raw_query: str) -> str:
    tokens = re.findall(r"[a-zA-Z0-9]{2,}", raw_query.lower())
    stop = {"the", "and", "for", "with", "how", "what", "can", "does", "this", "that", "from", "into", "are", "was", "why"}
    filtered = [t for t in tokens if t not in stop]
    if not filtered:
        filtered = tokens
    if not filtered:
        return ""
    return " OR ".join(f'"{t}"' for t in filtered[:12])


def search_chunks(
    db: Database,
    embedder: EmbeddingEngine,
    query: str,
    *,
    top_k: int = 6,
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid",
    include_images: bool = True,
) -> list[RetrievedChunk]:
    """Retrieve active chunks using semantic, keyword (FTS5), or hybrid RRF search."""
    q_vec = embedder.embed_query(query)
    fts_q = _fts_query(query)

    with db.session() as conn:
        type_filter = "" if include_images else "AND c.chunk_type != 'image_context'"
        rows = conn.execute(
            f"""
            SELECT c.chunk_id, c.article_id, c.article_title, c.url, c.section_heading,
                   c.content, c.chunk_type, c.image_ids_json, c.embedding_json
            FROM chunks c
            LEFT JOIN articles a ON c.article_id = a.article_id
            WHERE c.is_active = 1
              AND (a.is_active = 1 OR c.chunk_type = 'expert_knowledge')
              {type_filter}
            """
        ).fetchall()

        if not rows:
            return []

        chunk_map: dict[str, dict] = {}
        semantic_scores: dict[str, float] = {}

        for row in rows:
            cid = row["chunk_id"]
            chunk_map[cid] = dict(row)
            vec = loads_vec(row["embedding_json"])
            sim = cosine_similarity(q_vec, vec) if vec else 0.0
            semantic_scores[cid] = max(0.0, sim)

        keyword_ranks: dict[str, int] = {}
        keyword_scores: dict[str, float] = {}
        if fts_q:
            try:
                fts_rows = conn.execute(
                    """
                    SELECT chunk_id, -bm25(chunks_fts) AS bm25_score
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                    ORDER BY bm25(chunks_fts)
                    LIMIT 40
                    """,
                    (fts_q,),
                ).fetchall()
                rank = 1
                max_bm25 = max((float(r["bm25_score"]) for r in fts_rows), default=1.0) or 1.0
                for r in fts_rows:
                    cid = r["chunk_id"]
                    if cid in chunk_map:
                        keyword_ranks[cid] = rank
                        keyword_scores[cid] = max(0.0, min(1.0, float(r["bm25_score"]) / max_bm25))
                        rank += 1
            except Exception:
                pass

    semantic_sorted = sorted(semantic_scores.items(), key=lambda x: x[1], reverse=True)
    semantic_ranks = {cid: idx + 1 for idx, (cid, _) in enumerate(semantic_sorted)}

    results: list[RetrievedChunk] = []
    rrf_k = 20.0
    q_terms = set(re.findall(r"[a-z0-9]{3,}", query.lower()))

    for cid, row in chunk_map.items():
        sem = semantic_scores.get(cid, 0.0)
        kw = keyword_scores.get(cid, 0.0)

        if mode == "semantic":
            final_score = sem
        elif mode == "keyword":
            final_score = kw
        else:
            # Hybrid RRF + normalized score blend + lightweight title/heading match bonus
            rrf_sem = (1.0 / (rrf_k + semantic_ranks.get(cid, 999))) if sem >= 0.12 else 0.0
            rrf_kw = (1.0 / (rrf_k + keyword_ranks[cid])) if cid in keyword_ranks else 0.0
            max_rrf = (1.0 / (rrf_k + 1)) * 2.0
            rrf_norm = (rrf_sem + rrf_kw) / max_rrf

            title_text = (row["article_title"] + " " + row["section_heading"]).lower()
            title_hits = sum(1 for t in q_terms if t in title_text)
            title_bonus = min(0.12, title_hits * 0.04) if (sem >= 0.10 or kw > 0.0) else 0.0

            final_score = min(1.0, 0.45 * sem + 0.35 * kw + 0.20 * rrf_norm + title_bonus)

        if mode == "keyword" and kw <= 0.0:
            continue

        results.append(
            RetrievedChunk(
                chunk_id=cid,
                article_id=row["article_id"],
                article_title=row["article_title"],
                url=row["url"],
                section_heading=row["section_heading"],
                content=row["content"],
                chunk_type=row["chunk_type"],
                image_ids=json.loads(row["image_ids_json"] or "[]"),
                score=round(float(final_score), 4),
                semantic_score=round(float(sem), 4),
                keyword_score=round(float(kw), 4),
            )
        )

    results.sort(key=lambda r: r.score, reverse=True)
    return results[:top_k]

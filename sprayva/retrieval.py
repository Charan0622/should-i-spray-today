"""BM25 retrieval over the label / extension / test-fixture markdown corpus.

Documents are split into chunks at '## ' headings. Chunk IDs look like
'label_glyphosate#wind-and-drift' and are the citation keys used everywhere.
Pure Python (rank-bm25): no embeddings or GPU needed.
"""
from __future__ import annotations

import re
from functools import lru_cache

import yaml
from rank_bm25 import BM25Okapi

from .config import DOCS_DIR

STOP = set("""a an the and or of to in on for at by is are was be it this that with as from if can do
does not no you your i my me we our should when what which how about into than then there their""".split())


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def tokenize(text: str) -> list[str]:
    toks = re.findall(r"[a-záéíóúñ0-9]+", text.lower())
    return [t for t in toks if t not in STOP]


def _parse_doc(path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    meta, body = {}, raw
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    return meta, body


@lru_cache(maxsize=1)
def load_chunks() -> list[dict]:
    chunks = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        meta, body = _parse_doc(path)
        title = meta.get("title", path.stem)
        parts = re.split(r"^## +(.+)$", body, flags=re.M)
        intro = parts[0].strip()
        sections = list(zip(parts[1::2], parts[2::2]))
        if intro:
            sections.insert(0, ("Overview", intro))
        for heading, text in sections:
            text = text.strip()
            if not text:
                continue
            chunks.append({
                "chunk_id": f"{path.stem}#{slug(heading)}",
                "doc": path.stem,
                "title": title,
                "heading": heading.strip(),
                "source_type": meta.get("source_type", "unknown"),
                "source_url": meta.get("source_url", ""),
                "text": text,
            })
    return chunks


@lru_cache(maxsize=1)
def _index():
    chunks = load_chunks()
    corpus = [tokenize(f"{c['title']} {c['heading']} {c['text']}") for c in chunks]
    return BM25Okapi(corpus), chunks


def search(query: str, k: int = 4, max_chars: int = 550) -> list[dict]:
    bm25, chunks = _index()
    scores = bm25.get_scores(tokenize(query))
    ranked = sorted(range(len(chunks)), key=lambda i: -scores[i])[:k]
    out = []
    for i in ranked:
        if scores[i] <= 0:
            continue
        c = dict(chunks[i])
        c["score"] = round(float(scores[i]), 2)
        if len(c["text"]) > max_chars:
            c["text"] = c["text"][:max_chars].rsplit(" ", 1)[0] + " ..."
        out.append(c)
    return out


def get_chunk(chunk_id: str) -> dict | None:
    return next((c for c in load_chunks() if c["chunk_id"] == chunk_id), None)

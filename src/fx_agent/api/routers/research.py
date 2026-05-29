from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from ...db.models import CBStatement
from ...rag.retriever import Retriever
from ..deps import SessionDep

router = APIRouter(prefix="/research", tags=["research"])


class StatementOut(BaseModel):
    id: int
    bank: str
    kind: str
    title: str
    url: str
    published_at: datetime
    extracted: dict | None


@router.get("/statements", response_model=list[StatementOut])
async def list_statements(
    session: SessionDep, bank: str | None = None, limit: int = 50
) -> list[StatementOut]:
    q = select(CBStatement).order_by(CBStatement.published_at.desc()).limit(limit)
    if bank:
        q = q.where(CBStatement.bank == bank.upper())
    rows = (await session.execute(q)).scalars().all()
    return [
        StatementOut(
            id=r.id, bank=r.bank, kind=r.kind, title=r.title, url=r.url,
            published_at=r.published_at, extracted=r.extracted,
        )
        for r in rows
    ]


class RAGHit(BaseModel):
    bank: str
    title: str
    published_at: datetime
    score: float
    cosine: float
    recency_weight: float
    snippet: str


@router.get("/search", response_model=list[RAGHit])
async def search(query: str, top_k: int = 6, bank: str | None = None) -> list[RAGHit]:
    if not query.strip():
        raise HTTPException(400, "query must be non-empty")
    try:
        retr = Retriever()
        hits = retr.search(query, top_k=top_k, bank_filter=bank.upper() if bank else None)
    except Exception as e:
        raise HTTPException(503, f"RAG unavailable: {e}") from e
    return [
        RAGHit(
            bank=h.meta.bank,
            title=h.meta.title,
            published_at=datetime.fromisoformat(h.meta.published_at_iso),
            score=h.score,
            cosine=h.cosine,
            recency_weight=h.recency_weight,
            snippet=h.meta.text[:600],
        )
        for h in hits
    ]

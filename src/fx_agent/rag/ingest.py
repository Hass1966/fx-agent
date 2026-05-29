"""End-to-end RAG ingestion.

For each CB statement that isn't yet chunked/embedded/extracted, we:
  1. Chunk the body
  2. Embed each chunk
  3. Persist chunks to DB and vectors to FAISS
  4. Run the LLM extractor over the full body
  5. Write the structured stance back onto the statement
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm.attributes import flag_modified  # noqa: F401

from ..config import get_settings
from ..db.engine import get_session
from ..db.models import CBChunk, CBStatement
from ..exceptions import ExtractionFailed
from ..logging_setup import get_logger
from .chunker import chunk_text
from .embeddings import make_embedder
from .extractor import StanceExtractor
from .vectorstore import ChunkMeta, FAISSStore

_log = get_logger(__name__)


async def ingest_recent_statements(*, limit: int = 50, do_extract: bool = True) -> dict[str, int]:
    """Process up to `limit` not-yet-embedded statements."""
    settings = get_settings()
    embedder = make_embedder()
    store = FAISSStore(
        dim=embedder.dim,
        index_path=settings.rag_index_path,
        meta_path=settings.rag_meta_path,
    )

    embedded = 0
    extracted = 0

    async with get_session() as session:
        # statements that have no chunks yet
        stmts = (
            await session.execute(
                select(CBStatement)
                .order_by(CBStatement.published_at.desc())
                .limit(limit)
            )
        ).scalars().all()

        for stmt in stmts:
            existing_chunks = (
                await session.execute(
                    select(CBChunk.id).where(CBChunk.statement_id == stmt.id)
                )
            ).first()
            if existing_chunks is None:
                chunks = chunk_text(stmt.body)
                if not chunks:
                    continue
                vectors = embedder.encode([c.text for c in chunks])
                metas: list[ChunkMeta] = []
                for c, _vec in zip(chunks, vectors, strict=True):
                    db_chunk = CBChunk(
                        statement_id=stmt.id,
                        chunk_index=c.index,
                        text=c.text,
                        token_count=c.token_estimate,
                        embedding_model=getattr(embedder, "model_name", "unknown"),
                        embedded_at=datetime.now(tz=UTC),
                    )
                    session.add(db_chunk)
                    await session.flush()
                    metas.append(
                        ChunkMeta(
                            chunk_id=db_chunk.id,
                            statement_id=stmt.id,
                            bank=stmt.bank,
                            published_at_iso=stmt.published_at.isoformat(),
                            title=stmt.title,
                            text=c.text,
                        )
                    )
                store.add(vectors, metas)
                embedded += len(chunks)

            # extraction
            if do_extract and stmt.extracted is None:
                try:
                    async with StanceExtractor() as ex:
                        result = await ex.extract(
                            bank=stmt.bank,
                            title=stmt.title,
                            published_at=stmt.published_at,
                            body=stmt.body,
                        )
                    payload = result.model_dump()
                    await session.execute(
                        update(CBStatement)
                        .where(CBStatement.id == stmt.id)
                        .values(extracted=payload)
                    )
                    extracted += 1
                except ExtractionFailed as e:
                    _log.warning(
                        "rag.extract_failed",
                        bank=stmt.bank,
                        url=stmt.url,
                        error=str(e),
                    )
                except Exception as e:
                    # str(e) is often empty (e.g. bare httpx errors), which made
                    # these failures undiagnosable — include the exception type.
                    _log.warning(
                        "rag.extract_unexpected",
                        bank=stmt.bank,
                        url=stmt.url,
                        error_type=type(e).__name__,
                        error=str(e) or repr(e),
                    )

        await session.commit()

    store.persist()
    return {"chunks_embedded": embedded, "stances_extracted": extracted}

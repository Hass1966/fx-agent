# 05 — RAG Layer

The RAG layer has two outputs:

1. **A FAISS index of CB statement chunks** — used by the Research page
   and by the Communications agent to surface evidence text.
2. **A structured stance object per statement** — written into
   `cb_statements.extracted` (JSONB) and consumed by the feature layer
   as `stance_{ccy}` columns.

Both outputs are derived from the same input: a `cb_statements` row.

## `schemas.py` — the contract with the LLM

```python
class ExtractedStance(BaseModel):
    bank: str
    hawkishness: float = Field(..., ge=-1.0, le=1.0)
    stance_summary: str = Field(..., max_length=500)
    rate_direction: Literal["hike", "cut", "hold", "unclear"]
    key_drivers: list[str] = Field(default_factory=list, max_length=8)
    economic_concerns: list[str] = Field(default_factory=list, max_length=8)
    forward_guidance: str | None = Field(None, max_length=500)
    confidence: float = Field(..., ge=0.0, le=1.0)
```

Pydantic validates everything: numeric ranges, string lengths, list
sizes, enum values. The LLM is told to produce *this exact shape*; if
it produces something invalid, we raise `ExtractionFailed` and the
caller logs + skips.

This is the right way to integrate LLMs into pipelines: a typed
contract enforced after generation, not "trust the model".

## `chunker.py`

Why we chunk: embeddings work on bounded text. Statements run thousands
of words; one embedding per statement loses local detail. ~512-token
sliding windows with overlap is a good default for paragraph-level
retrieval.

```python
def chunk_text(text, *, max_tokens=512, stride_tokens=64):
    paragraphs = [p.strip() for p in _PARA_RE.split(text.strip()) if p.strip()]
    chunks = []
    current, current_tokens = [], 0
    for p in paragraphs:
        p_tokens = _estimate_tokens(p)
        if current_tokens + p_tokens > max_tokens and current:
            chunks.append(Chunk(...))
            # carry tail of length `stride_tokens` into next chunk
            tail, tail_tokens = [], 0
            for q in reversed(current):
                qt = _estimate_tokens(q)
                if tail_tokens + qt > stride_tokens:
                    break
                tail.insert(0, q)
                tail_tokens += qt
            current = tail + [p]
            current_tokens = tail_tokens + p_tokens
        else:
            current.append(p)
            current_tokens += p_tokens
    if current:
        chunks.append(Chunk(...))
    return chunks
```

Token estimation is `len(text) // 4` — close enough for sizing without
adding a tiktoken dependency to the chunker. We use a real tokenizer
elsewhere when token counts matter for billing or context windows.

The trailing-paragraph carry is the "overlap" — when chunk N ends with
a paragraph about "core CPI", chunk N+1 starts with the same paragraph
so a retrieval matching the next sentence about "services inflation"
still has the surrounding context.

## `embeddings.py`

Two embedders behind a `Protocol`:

```python
class Embedder(Protocol):
    dim: int
    def encode(self, texts: list[str]) -> np.ndarray: ...
```

`Protocol` is duck typing made explicit. We don't need a common base
class; we just need both implementations to have `dim` and `encode`.

### `SentenceTransformerEmbedder` (primary)

`all-MiniLM-L6-v2` — 80 MB, 384-dim, CPU-friendly, well-suited to
short-paragraph English text. We normalise embeddings so that inner
product == cosine similarity:

```python
vecs = self._model.encode(
    texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
)
```

### `OllamaEmbedder` (fallback)

If sentence-transformers fails to load (rare but possible — disk
space, Python version mismatch), we fall back to Ollama's
`nomic-embed-text`:

```python
def make_embedder() -> Embedder:
    try:
        return SentenceTransformerEmbedder()
    except Exception as e:
        _log.warning("rag.embedder.local_failed_fallback_ollama", error=str(e))
        return OllamaEmbedder()
```

Defensive engineering: the primary path is preferred but the system
keeps working if it can't load.

## `vectorstore.py`

FAISS `IndexFlatIP` (flat inner product). We chose flat because:

- The corpus is tiny by FAISS standards (<<100k chunks).
- Flat indexes are trivially rebuildable from `cb_chunks` in Postgres.
- Inner product on normalised vectors is cosine similarity exactly.

The metadata sidecar holds `ChunkMeta` per vector — chunk_id,
statement_id, bank, published_at, title, text. The metadata is what
the UI displays; the vectors are what FAISS searches.

```python
@dataclass
class FAISSStore:
    dim: int
    index_path: Path
    meta_path: Path
    index: faiss.IndexFlatIP = field(init=False)
    metas: list[ChunkMeta] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.index_path.exists():
            self.index = faiss.read_index(str(self.index_path))
            with self.meta_path.open("rb") as fh:
                self.metas = pickle.load(fh)
        else:
            self.index = faiss.IndexFlatIP(self.dim)
            self.metas = []
```

`__post_init__` is dataclass's hook for "do this after the fields are
set". Loading the index here means callers don't have to remember to.

## `prompts.py`

The system prompt is **strict**:

```
Return STRICT JSON only, matching the schema. No prose, no markdown, no preamble.

Schema:
{
  "bank": str,
  "hawkishness": float,
  ...
}

Rules:
- Read the entire statement before deciding.
- Hawkishness should reflect both tone AND policy implication.
- If the statement is unrelated to monetary policy, set rate_direction="unclear" and confidence<=0.3.
- Output JSON only.
```

Three patterns worth copying:

1. **Schema in the prompt** — the model sees the same shape the
   validator enforces, which dramatically reduces the rate of
   validation failures.
2. **Explicit "JSON only" rule** — repeated. LLMs love to add
   "Here is the analysis:" before JSON.
3. **Failure mode rule** — tell the model what to do when the input
   doesn't match the expected domain. Without this it tends to
   hallucinate.

## `extractor.py`

Ollama in JSON mode + Pydantic:

```python
resp = await self._client.post(
    f"{self._host}/api/chat",
    json={
        "model": self.model,
        "format": "json",
        "options": {"temperature": 0.0},
        "stream": False,
        "messages": [
            {"role": "system", "content": EXTRACTION_SYSTEM},
            {"role": "user", "content": user},
        ],
    },
)
resp.raise_for_status()
data = resp.json()
content = data.get("message", {}).get("content", "")
try:
    parsed = json.loads(content)
except json.JSONDecodeError as e:
    raise ExtractionFailed(f"Ollama returned non-JSON: {content[:200]}") from e
parsed.setdefault("bank", bank)
try:
    return ExtractedStance.model_validate(parsed)
except ValidationError as e:
    raise ExtractionFailed(f"schema validation failed: {e}") from e
```

`format="json"` forces Ollama's JSON-mode (works for all current
versions). `temperature=0.0` for determinism (rerunning the same input
should give the same output).

The `from e` chains the exception — the traceback will show both the
domain exception we raised and the underlying parse error.

## `ingest.py`

End-to-end: chunk → embed → persist chunks → index in FAISS → extract
stance → write to statement.

```python
async def ingest_recent_statements(*, limit=50, do_extract=True):
    settings = get_settings()
    embedder = make_embedder()
    store = FAISSStore(dim=embedder.dim, ...)

    async with get_session() as session:
        stmts = (await session.execute(
            select(CBStatement).order_by(CBStatement.published_at.desc()).limit(limit)
        )).scalars().all()
        for stmt in stmts:
            existing_chunks = (await session.execute(
                select(CBChunk.id).where(CBChunk.statement_id == stmt.id)
            )).first()
            if existing_chunks is None:
                chunks = chunk_text(stmt.body)
                vectors = embedder.encode([c.text for c in chunks])
                ...
                store.add(vectors, metas)
                embedded += len(chunks)
            if do_extract and stmt.extracted is None:
                try:
                    async with StanceExtractor() as ex:
                        result = await ex.extract(...)
                    await session.execute(
                        update(CBStatement)
                        .where(CBStatement.id == stmt.id)
                        .values(extracted=result.model_dump())
                    )
                except ExtractionFailed as e:
                    _log.warning("rag.extract_failed", bank=stmt.bank, ...)
        await session.commit()
    store.persist()
```

Two idempotency checks: skip chunking if chunks already exist; skip
extraction if `extracted` is non-null. Re-running ingest is safe and
cheap — it only processes new statements.

The `.persist()` at the end writes the FAISS index and pickle sidecar
to disk. If the process dies between updating Postgres and persisting
FAISS, the next run rebuilds chunks for the affected statements (they
have no FAISS vectors yet) — there's no inconsistency.

## `retriever.py`

Cosine + recency:

```python
class Retriever:
    def search(self, query, *, top_k=8, bank_filter=None):
        q = self._embedder.encode([query])[0]
        raw = self._store.search(q, top_k=top_k * 3)
        ...
        for cos, meta in raw:
            if bank_filter is not None and meta.bank != bank_filter:
                continue
            pub_at = datetime.fromisoformat(meta.published_at_iso)
            age_days = max(0.0, (now - pub_at).total_seconds() / 86400.0)
            recency = math.exp(-math.log(2) * age_days / self._half_life)
            rescored.append(RetrievedHit(score=cos * recency, ...))
        rescored.sort(key=lambda r: -r.score)
        return rescored[:top_k]
```

We retrieve 3× the requested top-k to leave room for bank filtering
and recency rescoring. The half-life decay (60 days by default)
ensures a year-old ECB statement doesn't win over a recent one even if
the text is more similar to the query.

## How the layer plugs into features

The Communications agent reads `cb_statements.extracted` and the
features layer (`sentiment_features.py`) reads the same column at
training time. **Both consume the same artefact.** This is why the
extractor's output schema is so tight — multiple downstream consumers
rely on it.

```python
# features/sentiment_features.py
def _hawk(x: object) -> float:
    if isinstance(x, dict):
        v = x.get("hawkishness", 0.0)
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0
    return 0.0
```

We're forgiving on read: any malformed entry collapses to 0.0 rather
than blowing up the feature build.

## Where to read next

- `06-agentic-layer.md` — how the LangGraph orchestrator pulls all this
  together into actionable decisions.

"""Communications agent: blends RAG retrieval with extracted stance.

For each currency in the pair, we:
  1. Read the most recent extracted stance from `cb_statements`.
  2. Retrieve top-k chunks for a generic "policy stance" query, filtered
     to that bank, as evidence the UI/audit log can display.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import CBStatement
from ..logging_setup import get_logger
from ..metrics import agent_step_duration_seconds
from ..rag.retriever import Retriever
from ..rag.sentiment_features_map import CCY_TO_BANK  # provided below
from .reasoning_log import write_reasoning, write_step
from .state import AgentState

_log = get_logger(__name__)


async def _latest_stance(bank: str) -> dict | None:
    async with get_session() as session:
        row = await session.scalar(
            select(CBStatement)
            .where(CBStatement.bank == bank, CBStatement.extracted.is_not(None))
            .order_by(CBStatement.published_at.desc())
            .limit(1)
        )
    if row is None:
        return None
    return {
        "bank": row.bank,
        "published_at": row.published_at.isoformat(),
        "title": row.title,
        "extracted": row.extracted,
    }


async def communications_node(state: AgentState) -> AgentState:
    started_at = datetime.now(tz=UTC)
    pair = state["pair"]
    base = PAIR_BASE_CCY[pair]
    quote = PAIR_QUOTE_CCY[pair]

    stance: dict[str, float] = {}
    evidence: list[dict] = []
    for ccy in (base, quote):
        bank = CCY_TO_BANK.get(ccy)
        if bank is None:
            continue
        latest = await _latest_stance(bank)
        if latest is not None:
            ex = latest["extracted"] or {}
            stance[ccy] = float(ex.get("hawkishness", 0.0))
            evidence.append({"ccy": ccy, **latest})

    # RAG evidence chunks — only if FAISS index exists
    try:
        retriever = Retriever()
        for bank in (CCY_TO_BANK.get(base), CCY_TO_BANK.get(quote)):
            if not bank:
                continue
            hits = retriever.search(
                "current monetary policy stance and forward guidance",
                top_k=3,
                bank_filter=bank,
            )
            evidence.extend(
                {
                    "bank": h.meta.bank,
                    "title": h.meta.title,
                    "score": h.score,
                    "snippet": h.meta.text[:300],
                    "published_at": h.meta.published_at_iso,
                }
                for h in hits
            )
    except Exception as e:  # pragma: no cover
        _log.warning("agents.comms.retriever_failed", error=str(e))

    finished_at = datetime.now(tz=UTC)
    agent_step_duration_seconds.labels(agent="communications").observe(
        (finished_at - started_at).total_seconds()
    )

    state["cb_stance"] = stance
    state["cb_evidence"] = evidence
    decision_id = state.get("decision_id")
    if decision_id is not None:
        step_id = await write_step(
            decision_id=decision_id,
            agent="communications",
            started_at=started_at,
            finished_at=finished_at,
            inputs={"pair": pair},
            outputs={"stance": stance, "n_evidence": len(evidence)},
            error=None,
        )
        await write_reasoning(
            decision_id=decision_id,
            step_id=step_id,
            kind="rag",
            payload={"evidence": evidence[:6]},
        )
    state.setdefault("step_traces", []).append({"agent": "communications", "stance": stance})
    return state

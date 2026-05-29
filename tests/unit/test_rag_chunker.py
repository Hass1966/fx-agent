from __future__ import annotations

import pytest

from fx_agent.rag.chunker import chunk_text


@pytest.mark.unit
def test_chunker_emits_chunks():
    text = ("paragraph one. " * 80 + "\n\n" + "paragraph two. " * 80 + "\n\n" +
            "paragraph three. " * 80)
    chunks = chunk_text(text, max_tokens=200, stride_tokens=20)
    assert len(chunks) >= 2
    # successive chunks overlap by carrying the trailing paragraph forward
    assert chunks[0].text != chunks[1].text


@pytest.mark.unit
def test_chunker_short_text_single_chunk():
    chunks = chunk_text("short body", max_tokens=200)
    assert len(chunks) == 1
    assert chunks[0].text.startswith("short")

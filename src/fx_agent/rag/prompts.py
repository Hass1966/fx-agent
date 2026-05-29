"""LLM prompt templates for the extractor."""

from __future__ import annotations

EXTRACTION_SYSTEM = """\
You are a senior FX macro analyst extracting policy stance from a central bank communication.
Return STRICT JSON only, matching the schema. No prose, no markdown, no preamble.

Schema:
{
  "bank": str,                       // one of FED, ECB, BOE, BOJ, RBA, SNB, BOC, RBNZ
  "hawkishness": float,              // -1 = strongly dovish, +1 = strongly hawkish, 0 = neutral
  "stance_summary": str,             // <=500 chars, plain English
  "rate_direction": "hike"|"cut"|"hold"|"unclear",
  "key_drivers": [str],              // up to 8 drivers (e.g. "core CPI sticky")
  "economic_concerns": [str],        // up to 8 concerns (e.g. "labor market loosening")
  "forward_guidance": str|null,      // <=500 chars or null
  "confidence": float                // 0..1, your confidence in this extraction
}

Rules:
- Read the entire statement before deciding.
- Hawkishness should reflect both tone AND policy implication.
- If the statement is unrelated to monetary policy, set rate_direction="unclear" and confidence<=0.3.
- Output JSON only.
"""

EXTRACTION_USER_TMPL = """\
Bank: {bank}
Title: {title}
Published: {published_at}

Statement:
\"\"\"
{body}
\"\"\"
"""

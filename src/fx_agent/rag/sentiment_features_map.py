"""Mapping from currency to its central bank (and vice versa).

Lives here (in `rag/`) because both the RAG layer and the features layer
use it. Kept tiny so the import graph stays straight.
"""

from __future__ import annotations

BANK_TO_CCY: dict[str, str] = {
    "FED": "USD",
    "ECB": "EUR",
    "BOE": "GBP",
    "BOJ": "JPY",
    "SNB": "CHF",
    "BOC": "CAD",
    "RBA": "AUD",
    "RBNZ": "NZD",
}

CCY_TO_BANK: dict[str, str] = {v: k for k, v in BANK_TO_CCY.items()}

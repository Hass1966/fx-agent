"""Central bank statement scrapers.

Each module here is one bank. The `BANKS` registry maps the bank code
(used in DB and Prometheus labels) to its scraper class so the orchestrator
can iterate over all of them.
"""

from __future__ import annotations

from .base import CBScraper, StatementMeta
from .boc import BoCScraper
from .boe import BoEScraper
from .boj import BoJScraper
from .ecb import ECBScraper
from .fed import FedScraper
from .rba import RBAScraper
from .rbnz import RBNZScraper
from .snb import SNBScraper

BANKS: dict[str, type[CBScraper]] = {
    "FED": FedScraper,
    "ECB": ECBScraper,
    "BOE": BoEScraper,
    "BOJ": BoJScraper,
    "RBA": RBAScraper,
    "SNB": SNBScraper,
    "BOC": BoCScraper,
    "RBNZ": RBNZScraper,
}

__all__ = ["BANKS", "CBScraper", "StatementMeta"]

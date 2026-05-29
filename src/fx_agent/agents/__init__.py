"""LangGraph agentic layer.

State flows through five agents:
   calendar -> communications -> signal -> risk -> execution
Each writes its inputs/outputs to a `decision_step` row keyed back to a
single `decisions` row that represents the tick.
"""

from __future__ import annotations

from .graph import build_graph
from .state import AgentState

__all__ = ["AgentState", "build_graph"]

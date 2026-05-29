"""LangGraph wiring.

Linear graph: calendar -> communications -> signal -> risk -> execution
We intentionally keep it acyclic; conditional branching lives inside the
risk and execution nodes (which short-circuit by writing the outcome).
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from .calendar_agent import calendar_node
from .communications_agent import communications_node
from .execution_agent import execution_node
from .risk_agent import risk_node
from .signal_agent import signal_node
from .state import AgentState


def build_graph():
    g: StateGraph = StateGraph(AgentState)
    g.add_node("calendar", calendar_node)
    g.add_node("communications", communications_node)
    g.add_node("signal", signal_node)
    g.add_node("risk", risk_node)
    g.add_node("execution", execution_node)

    g.set_entry_point("calendar")
    g.add_edge("calendar", "communications")
    g.add_edge("communications", "signal")
    g.add_edge("signal", "risk")
    g.add_edge("risk", "execution")
    g.add_edge("execution", END)

    return g.compile()

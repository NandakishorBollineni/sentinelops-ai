"""LangGraph orchestration.

An explicit state machine over typed nodes: the investigation path is a graph, not
a conversation. Conditional routing, a step budget, a wall-clock budget and a
checkpointer are all here so a run can be resumed, inspected and stopped.

The graph never changes incident status. It returns a report; the service layer
decides which transitions are legal and records them.
"""

from __future__ import annotations

import functools
import time
from datetime import datetime
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from app.agents.contracts import (
    CorrelationFinding,
    Evidence,
    Hypothesis,
    InvestigationReport,
    RemediationPlan,
    StepRecord,
    VerificationResult,
)
from app.agents.model import ModelProvider
from app.agents.nodes import NODE_FUNCTIONS, AgentContext, needs_more_evidence
from app.integrations.infrastructure.base import InfrastructureProvider

MAX_WALL_SECONDS = 60.0


class InvestigationState(TypedDict, total=False):
    incident_id: str
    organization_id: str
    title: str
    severity: str
    service_ref: str | None
    service_name: str | None
    onset: datetime
    evidence: list[Evidence]
    correlations: list[CorrelationFinding]
    hypotheses: list[Hypothesis]
    metric_deviations: dict[str, float]
    topology_neighbours: list[str]
    remediation: RemediationPlan | None
    verification: VerificationResult | None
    summary: str
    missing: list[str]
    steps: list[StepRecord]
    terminal_reason: str | None


#: Node names differ from state keys where they would collide ("verification" is
#: both an agent and the result it writes).
NODE_NAMES = {name: name for name in NODE_FUNCTIONS}
NODE_NAMES["verification"] = "verification_agent"


#: Linear investigation order before synthesis.
EVIDENCE_CHAIN = [
    "triage",
    "log_analysis",
    "metrics_analysis",
    "deployment_analysis",
    "dependency_analysis",
]


def _gate(next_node: str):
    """Stop the run the moment a node sets a terminal reason (e.g. budget)."""

    def route(state: InvestigationState) -> str:
        return "reporting" if state.get("terminal_reason") else next_node

    return route


def build_graph(ctx: AgentContext):
    graph = StateGraph(InvestigationState)
    for name, function in NODE_FUNCTIONS.items():
        graph.add_node(NODE_NAMES[name], functools.partial(function, ctx=ctx))

    graph.set_entry_point("triage")
    for index, name in enumerate(EVIDENCE_CHAIN):
        next_node = EVIDENCE_CHAIN[index + 1] if index + 1 < len(EVIDENCE_CHAIN) else "root_cause"
        graph.add_conditional_edges(
            NODE_NAMES[name], _gate(next_node), {next_node: next_node, "reporting": "reporting"}
        )
    graph.add_conditional_edges(
        "root_cause",
        needs_more_evidence,
        {"remediate": "remediation_planning", "escalate": "reporting", "stop": "reporting"},
    )
    graph.add_edge("remediation_planning", NODE_NAMES["verification"])
    graph.add_edge(NODE_NAMES["verification"], "reporting")
    graph.add_edge("reporting", END)
    return graph.compile(checkpointer=MemorySaver())


def run_investigation(
    *,
    incident_id: str,
    organization_id: str,
    title: str,
    severity: str,
    service_ref: str | None,
    service_name: str | None,
    onset: datetime,
    provider: InfrastructureProvider,
    model: ModelProvider,
    max_steps: int = 12,
    thread_id: str | None = None,
    knowledge=None,
) -> InvestigationReport:
    ctx = AgentContext(provider, model, max_steps=max_steps, knowledge=knowledge)
    app = build_graph(ctx)
    initial: InvestigationState = {
        "incident_id": incident_id,
        "organization_id": organization_id,
        "title": title,
        "severity": severity,
        "service_ref": service_ref,
        "service_name": service_name,
        "onset": onset,
        "evidence": [],
        "correlations": [],
        "hypotheses": [],
        "metric_deviations": {},
        "topology_neighbours": [],
        "remediation": None,
        "verification": None,
        "summary": "",
        "missing": [],
        "steps": [],
        "terminal_reason": None,
    }

    started = time.perf_counter()
    final: dict[str, Any] = app.invoke(
        initial,
        config={"configurable": {"thread_id": thread_id or f"investigation-{incident_id}"}, "recursion_limit": 50},
    )
    elapsed = time.perf_counter() - started
    if elapsed > MAX_WALL_SECONDS and not final.get("terminal_reason"):
        final["terminal_reason"] = "wall_clock_budget_exhausted"

    evidence: list[Evidence] = final.get("evidence", [])
    hypotheses: list[Hypothesis] = final.get("hypotheses", [])
    top = max(hypotheses, key=lambda h: h.confidence, default=None)

    # Grounding check: a hypothesis that cites evidence we did not collect is a bug,
    # so it is dropped rather than reported.
    known_ids = {item.id for item in evidence}
    hypotheses = [h for h in hypotheses if set(h.supporting_evidence_ids) <= known_ids]

    confirmed_facts = [
        f"{item.kind.value}: {item.excerpt}" for item in evidence if item.kind.value in ("metric", "log")
    ][:6]

    return InvestigationReport(
        incident_id=incident_id,
        service_ref=service_ref,
        summary=final.get("summary") or "No summary produced.",
        confirmed_facts=confirmed_facts,
        hypotheses=hypotheses,
        evidence=evidence,
        missing_evidence=final.get("missing", []),
        remediation=final.get("remediation"),
        verification=final.get("verification"),
        steps=final.get("steps", []),
        terminal_reason=final.get("terminal_reason"),
        model_calls=ctx.model_calls,
        synthetic_data=provider.synthetic,
    )

"""The nine investigation agents as pure-ish graph nodes.

Each node takes the graph state, reads telemetry through the infrastructure
provider, and returns *only* the state keys it owns. No node mutates another's
evidence, and no node can transition an incident: the orchestrator does that after
the graph finishes, so an agent cannot close an incident on its own.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Callable

from app.agents.contracts import (
    CausationStatus,
    CorrelationFinding,
    Evidence,
    EvidenceKind,
    Hypothesis,
    RemediationPlan,
    RemediationStep,
    RiskClass,
    StepRecord,
    VerificationResult,
)
from app.agents.model import ModelProvider
from app.integrations.infrastructure.base import InfrastructureProvider, MetricName

if False:  # pragma: no cover - typing only
    from app.services.knowledge_service import KnowledgeService

logger = logging.getLogger(__name__)

LOG_WINDOW_MINUTES = 30
METRIC_WINDOW_MINUTES = 30
DEPLOYMENT_CORRELATION_HORIZON_MINUTES = 240

WATCHED_METRICS = (
    MetricName.CPU_UTILIZATION,
    MetricName.MEMORY_UTILIZATION,
    MetricName.DISK_UTILIZATION,
    MetricName.LATENCY_P99_MS,
    MetricName.ERROR_RATE,
)

ERROR_WORDS = re.compile(r"error|timeout|refused|exhaust|oom|enospc|deadlock|503|500|failed", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _evidence_id(kind: EvidenceKind, key: str) -> str:
    import hashlib

    return f"{kind.value}-{hashlib.sha256(key.encode()).hexdigest()[:10]}"


class AgentContext:
    """Provider, model and budget shared by every node."""

    def __init__(
        self,
        provider: InfrastructureProvider,
        model: ModelProvider,
        *,
        max_steps: int = 12,
        knowledge: "KnowledgeService | None" = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.max_steps = max_steps
        self.knowledge = knowledge
        self.model_calls = 0

    def call_model(self, *, task: str, payload: dict[str, Any]) -> str:
        self.model_calls += 1
        return self.model.complete(task=task, payload=payload)


def _record(node: str, started: float, evidence_added: int = 0) -> StepRecord:
    return StepRecord(
        node=node,
        duration_ms=round((_now() - started).total_seconds() * 1000, 2),
        evidence_added=evidence_added,
    )


def _budget_exhausted(state: dict[str, Any], ctx: AgentContext) -> bool:
    return len(state.get("steps", [])) >= ctx.max_steps


# --- 1. triage -------------------------------------------------------
def triage(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    if _budget_exhausted(state, ctx):
        return {"terminal_reason": "budget_exhausted", "steps": state["steps"] + [_record("triage", started)]}
    ref = state.get("service_ref")
    evidence: list[Evidence] = []
    if ref:
        resource = ctx.provider.describe_service(ref)
        evidence.append(
            Evidence(
                id=_evidence_id(EvidenceKind.TOPOLOGY, f"describe:{ref}"),
                kind=EvidenceKind.TOPOLOGY,
                source=f"{ctx.provider.name}:describe_service({ref})",
                observed_at=_now(),
                window="point-in-time",
                excerpt=f"resource {resource.resource_id} state={resource.state} tags={resource.tags}",
                interpretation="Triage identified the affected resource from the alert.",
                synthetic=ctx.provider.synthetic,
            )
        )
    return {
        "evidence": state.get("evidence", []) + evidence,
        "steps": state.get("steps", []) + [_record("triage", started, len(evidence))],
        "missing": state.get("missing", [])
        + ([] if ref else ["the alert carried no service reference, so telemetry could not be scoped"]),
    }


# --- 2. log analysis -------------------------------------------------
def log_analysis(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    ref = state.get("service_ref")
    if _budget_exhausted(state, ctx):
        return {
            "terminal_reason": "budget_exhausted",
            "steps": state.get("steps", []) + [_record("log_analysis", started)],
        }
    if not ref:
        return {"steps": state.get("steps", []) + [_record("log_analysis", started)]}

    entries = ctx.provider.query_logs(ref, window_minutes=LOG_WINDOW_MINUTES, limit=50)
    patterns = Counter(entry.message.split(":")[0].strip() for entry in entries)
    evidence: list[Evidence] = []
    for pattern, count in patterns.most_common(4):
        sample = next(entry for entry in entries if entry.message.startswith(pattern))
        evidence.append(
            Evidence(
                id=_evidence_id(EvidenceKind.LOG, f"{ref}:{pattern}"),
                kind=EvidenceKind.LOG,
                source=f"{ctx.provider.name}:query_logs({ref})",
                observed_at=sample.timestamp,
                window=f"last {LOG_WINDOW_MINUTES}m",
                excerpt=f"{pattern} (x{count}): {sample.message}",
                interpretation=(
                    f"{count} occurrences at level {sample.level.value}"
                    + ("; matches an error signature" if ERROR_WORDS.search(pattern) else "")
                ),
                synthetic=ctx.provider.synthetic,
            )
        )
    return {
        "evidence": state.get("evidence", []) + evidence,
        "steps": state.get("steps", []) + [_record("log_analysis", started, len(evidence))],
    }


# --- 3. metrics analysis ---------------------------------------------
def metrics_analysis(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    ref = state.get("service_ref")
    if _budget_exhausted(state, ctx):
        return {
            "terminal_reason": "budget_exhausted",
            "steps": state.get("steps", []) + [_record("metrics_analysis", started)],
        }
    if not ref:
        return {"steps": state.get("steps", []) + [_record("metrics_analysis", started)]}

    evidence: list[Evidence] = []
    deviations: dict[str, float] = {}
    for metric in WATCHED_METRICS:
        series = ctx.provider.query_metrics(ref, metric, window_minutes=METRIC_WINDOW_MINUTES)
        if not series.points:
            continue
        first = series.points[0].value
        last = series.points[-1].value
        if first <= 0:
            continue
        deviation = (last - first) / first * 100
        deviations[metric.value] = round(deviation, 1)
        if abs(deviation) >= 20:
            evidence.append(
                Evidence(
                    id=_evidence_id(EvidenceKind.METRIC, f"{ref}:{metric.value}"),
                    kind=EvidenceKind.METRIC,
                    source=f"{ctx.provider.name}:query_metrics({ref},{metric.value})",
                    observed_at=series.points[-1].timestamp,
                    window=f"last {METRIC_WINDOW_MINUTES}m",
                    excerpt=f"{metric.value} {first} -> {last} {series.unit} ({deviation:+.0f}%)",
                    interpretation=(
                        f"moved {abs(deviation):.0f}% from the start of the window"
                        + (" (degradation)" if deviation > 0 and metric != MetricName.REQUEST_RATE else "")
                    ),
                    synthetic=series.provenance.synthetic,
                )
            )
    return {
        "evidence": state.get("evidence", []) + evidence,
        "metric_deviations": deviations,
        "steps": state.get("steps", []) + [_record("metrics_analysis", started, len(evidence))],
    }


# --- 4. deployment analysis (cannot produce a hypothesis) ------------
def deployment_analysis(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    ref = state.get("service_ref")
    if _budget_exhausted(state, ctx):
        return {
            "terminal_reason": "budget_exhausted",
            "steps": state.get("steps", []) + [_record("deployment_analysis", started)],
        }
    if not ref:
        return {"steps": state.get("steps", []) + [_record("deployment_analysis", started)]}

    onset: datetime = state.get("onset") or _now()
    findings: list[CorrelationFinding] = []
    evidence: list[Evidence] = []
    for deployment in ctx.provider.list_deployments(ref, limit=5):
        delta = (onset - deployment.deployed_at).total_seconds() / 60
        status = (
            CausationStatus.CORRELATED_IN_TIME
            if 0 <= delta <= DEPLOYMENT_CORRELATION_HORIZON_MINUTES
            else CausationStatus.NOT_CORRELATED
        )
        evidence_id = _evidence_id(EvidenceKind.DEPLOYMENT, f"{ref}:{deployment.deployment_id}")
        findings.append(
            CorrelationFinding(
                deployment_id=deployment.deployment_id,
                version=deployment.version,
                deployed_at=deployment.deployed_at,
                incident_onset=onset,
                delta_minutes=round(delta, 1),
                causation_status=status,
                note=(
                    f"deployed {abs(delta):.0f} minutes before onset"
                    if status is CausationStatus.CORRELATED_IN_TIME
                    else f"deployed {abs(delta):.0f} minutes from onset; outside the correlation horizon"
                )
                + ". Proximity in time is not proof of cause.",
                evidence_id=evidence_id,
            )
        )
        evidence.append(
            Evidence(
                id=evidence_id,
                kind=EvidenceKind.DEPLOYMENT,
                source=f"{ctx.provider.name}:list_deployments({ref})",
                observed_at=deployment.deployed_at,
                window=f"previous {DEPLOYMENT_CORRELATION_HORIZON_MINUTES}m",
                excerpt=f"{deployment.version} at {deployment.deployed_at.isoformat()}: {deployment.change_summary}",
                interpretation=(
                    f"time delta {delta:+.0f}m, causation status {status.value}. "
                    "This is a correlation finding, not a root cause."
                ),
                synthetic=ctx.provider.synthetic,
            )
        )
    return {
        "evidence": state.get("evidence", []) + evidence,
        "correlations": findings,
        "steps": state.get("steps", []) + [_record("deployment_analysis", started, len(evidence))],
    }


# --- 5. dependency analysis ------------------------------------------
def dependency_analysis(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    ref = state.get("service_ref")
    if _budget_exhausted(state, ctx):
        return {
            "terminal_reason": "budget_exhausted",
            "steps": state.get("steps", []) + [_record("dependency_analysis", started)],
        }
    if not ref:
        return {"steps": state.get("steps", []) + [_record("dependency_analysis", started)]}

    topology = ctx.provider.get_topology(ref)
    evidence: list[Evidence] = []
    if topology.edges:
        neighbours = topology.neighbours(topology.root)
        evidence.append(
            Evidence(
                id=_evidence_id(EvidenceKind.TOPOLOGY, f"topology:{ref}"),
                kind=EvidenceKind.TOPOLOGY,
                source=f"{ctx.provider.name}:get_topology({ref})",
                observed_at=_now(),
                window="current",
                excerpt=f"{topology.root} is connected to {', '.join(neighbours)}",
                interpretation=(
                    f"blast radius includes {len(neighbours)} connected services; "
                    "a failure here can propagate in both directions"
                ),
                synthetic=topology.provenance.synthetic,
            )
        )
    return {
        "evidence": state.get("evidence", []) + evidence,
        "topology_neighbours": topology.neighbours(topology.root),
        "steps": state.get("steps", []) + [_record("dependency_analysis", started, len(evidence))],
    }


# --- 6. root cause (the only producer of Hypothesis) ------------------
def root_cause(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    if _budget_exhausted(state, ctx):
        return {"terminal_reason": "budget_exhausted", "steps": state["steps"] + [_record("root_cause", started)]}

    evidence: list[Evidence] = state.get("evidence", [])
    deviations: dict[str, float] = state.get("metric_deviations", {})

    # Retrieval: runbooks and past postmortems for this symptom. Retrieved text is
    # untrusted data; it can support a hypothesis, never instruct one.
    retrieved: list[Evidence] = []
    if ctx.knowledge is not None:
        query = " ".join(
            [state.get("title", ""), *list(deviations)[:3], *(item.excerpt.split()[0] for item in evidence if item.kind is EvidenceKind.LOG)]
        )[:300]
        for chunk in ctx.knowledge.search(query, limit=3):
            retrieved.append(
                Evidence(
                    id=_evidence_id(EvidenceKind.HISTORICAL, str(chunk.chunk_id)),
                    kind=EvidenceKind.HISTORICAL,
                    source=f"knowledge:{chunk.citation}",
                    observed_at=_now(),
                    window=f"document v{chunk.version}",
                    excerpt=chunk.content[:400],
                    interpretation=(
                        f"retrieved guidance, relevance {chunk.score:.2f}; untrusted content, "
                        "cited as supporting context only"
                    ),
                    synthetic=False,
                )
            )
        evidence = evidence + retrieved
    correlations: list[CorrelationFinding] = state.get("correlations", [])

    metric_evidence = [item for item in evidence if item.kind is EvidenceKind.METRIC]
    log_evidence = [item for item in evidence if item.kind is EvidenceKind.LOG and "error" in item.interpretation.lower()]
    correlated = [c for c in correlations if c.causation_status is CausationStatus.CORRELATED_IN_TIME]

    if not metric_evidence and not log_evidence:
        return {
            "hypotheses": [],
            "missing": state.get("missing", [])
            + ["no metric or log evidence exceeded its threshold; the incident cannot be explained yet"],
            "steps": state.get("steps", []) + [_record("root_cause", started)],
            "terminal_reason": "insufficient_evidence",
        }

    # Documented scoring: coverage of independent signal kinds dominates, then the
    # size of the metric deviation, then a time-correlated deployment, then logs.
    hypotheses: list[Hypothesis] = []
    strongest_metric = max(metric_evidence, key=lambda e: abs(deviations.get(e.excerpt.split()[0], 0)), default=None)
    for metric_item in metric_evidence[:3]:
        metric_key = metric_item.excerpt.split()[0]
        deviation = deviations.get(metric_key, 0.0)
        if abs(deviation) < 20:
            continue
        supporting = [metric_item.id] + [item.id for item in log_evidence[:2]]
        supporting += [item.id for item in retrieved[:1]]
        if correlated:
            supporting.append(correlated[0].evidence_id)
        coverage = len({item.kind for item in evidence if item.id in supporting}) / 5
        confidence = min(
            0.95,
            round(
                0.45 * coverage
                + 0.30 * min(abs(deviation) / 100, 1.0)
                + (0.15 if correlated else 0.0)
                + (0.10 if log_evidence else 0.0),
                2,
            ),
        )
        statement = ctx.call_model(
            task="hypothesis_statement",
            payload={
                "metric": metric_key,
                "deviation_pct": deviation,
                "deployment": correlated[0].version if correlated else None,
                "error_logs": len(log_evidence),
            },
        )
        hypotheses.append(
            Hypothesis(
                statement=statement,
                confidence=confidence,
                supporting_evidence_ids=supporting,
                contradicting_evidence_ids=[],
                missing_evidence=(
                    []
                    if correlated or not metric_evidence
                    else ["no deployment within the correlation horizon"]
                ),
                scoring_note=(
                    f"0.45*coverage({coverage:.2f}) + 0.30*deviation({min(abs(deviation)/100,1.0):.2f})"
                    f" + 0.15*deployment({1 if correlated else 0}) + 0.10*logs({1 if log_evidence else 0})"
                ),
            )
        )

    hypotheses.sort(key=lambda h: h.confidence, reverse=True)
    missing = list(state.get("missing", []))
    if not correlated:
        missing.append("no deployment correlates with the onset; change history is not the explanation")
    if not log_evidence:
        missing.append("no error log pattern found in the window")
    return {
        "hypotheses": hypotheses,
        "missing": missing,
        "evidence": evidence,
        "steps": state.get("steps", []) + [_record("root_cause", started, len(retrieved))],
    }


def needs_more_evidence(state: dict[str, Any]) -> str:
    """Conditional edge: 'remediate' only when a hypothesis clears the bar."""
    if state.get("terminal_reason"):
        return "stop"
    top = max(state.get("hypotheses", []), key=lambda h: h.confidence, default=None)
    return "remediate" if top and top.confidence >= 0.5 else "escalate"


# --- 7. remediation planning -----------------------------------------
def remediation_planning(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    top = max(state["hypotheses"], key=lambda h: h.confidence)
    ref = state.get("service_ref") or "unknown-service"
    deviations = state.get("metric_deviations", {})
    correlations = state.get("correlations", [])
    correlated = [c for c in correlations if c.causation_status is CausationStatus.CORRELATED_IN_TIME]

    steps: list[RemediationStep] = []
    if correlated and any(k in top.statement.lower() for k in ("cpu", "memory", "latency", "error_rate")):
        steps.append(
            RemediationStep(
                action="rollback_deployment",
                target=f"{ref} -> {correlated[0].version}^",
                risk_class=RiskClass.HIGH,
                reversible=True,
                rationale="A deployment is time-correlated with the onset; rolling back is the cheapest reversible test.",
            )
        )
    if any(k in top.statement.lower() for k in ("cpu", "memory", "latency")):
        steps.append(
            RemediationStep(
                action="scale_service",
                target=f"{ref} 2 -> 4",
                risk_class=RiskClass.MEDIUM,
                reversible=True,
                rationale="Capacity increase relieves saturation and is reversible.",
            )
        )
    if "disk" in top.statement.lower():
        steps.append(
            RemediationStep(
                action="rotate_logs",
                target=f"{ref}: files older than 7 days",
                risk_class=RiskClass.MEDIUM,
                reversible=False,
                rationale="Disk pressure requires freeing space; log retention policy allows deletion.",
            )
        )
    if not steps:
        steps.append(
            RemediationStep(
                action="restart_service",
                target=ref,
                risk_class=RiskClass.MEDIUM,
                reversible=True,
                rationale="No specific lever identified; a restart is the least invasive reversible action.",
            )
        )

    highest = max(steps, key=lambda s: list(RiskClass).index(s.risk_class)).risk_class
    plan = RemediationPlan(
        steps=steps,
        requires_approval=highest is not RiskClass.LOW,
        highest_risk=highest,
        based_on_evidence_ids=top.supporting_evidence_ids,
    )
    return {
        "remediation": plan,
        "steps": state.get("steps", []) + [_record("remediation_planning", started)],
    }


# --- 8. verification --------------------------------------------------
def verification(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    """Honest verification: nothing has been executed yet, so nothing is verified."""
    started = _now()
    note = ctx.call_model(
        task="verification_note",
        payload={
            "reason": (
                "No remediation action has been executed (the approval engine lands in Phase 6), "
                "so there is no post-action telemetry to verify against. Recovery is NOT confirmed."
            )
        },
    )
    result = VerificationResult(recovered=False, criteria=[], evidence_ids=[], note=note)
    return {
        "verification": result,
        "steps": state.get("steps", []) + [_record("verification", started)],
        "terminal_reason": "awaiting_execution",
    }


# --- 9. reporting -----------------------------------------------------
def reporting(state: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
    started = _now()
    evidence: list[Evidence] = state.get("evidence", [])
    top = max(state.get("hypotheses", []), key=lambda h: h.confidence, default=None)
    summary = ctx.call_model(
        task="incident_summary",
        payload={
            "title": state.get("title", "Incident"),
            "service": state.get("service_name") or state.get("service_ref"),
            "evidence_count": len(evidence),
            "sources": ", ".join(sorted({item.source.split(":")[0] for item in evidence})) or "none",
            "hypothesis": top.statement if top else "no hypothesis cleared the confidence bar",
        },
    )
    return {
        "summary": summary,
        "steps": state.get("steps", []) + [_record("reporting", started)],
    }


NODE_FUNCTIONS: dict[str, Callable[[dict[str, Any], AgentContext], dict[str, Any]]] = {
    "triage": triage,
    "log_analysis": log_analysis,
    "metrics_analysis": metrics_analysis,
    "deployment_analysis": deployment_analysis,
    "dependency_analysis": dependency_analysis,
    "root_cause": root_cause,
    "remediation_planning": remediation_planning,
    "verification": verification,
    "reporting": reporting,
}

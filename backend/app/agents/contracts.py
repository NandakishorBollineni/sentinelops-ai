"""Typed contracts between agents.

The important property here is a structural one: **only the root-cause agent can
produce a Hypothesis**. The deployment agent returns `CorrelationFinding` objects,
which have no confidence, no supporting-evidence list and no way to become a
hypothesis. That is enforced by types, not by asking a model nicely in a prompt:

* `CorrelationFinding.to_hypothesis()` raises `TypeError`.
* `Hypothesis.model_validate(finding.model_dump())` fails validation (extra
  fields are forbidden, required fields are missing).
* `DeploymentAnalysis` has no `hypotheses` field at all.

`tests/test_agent_contracts.py` proves each of those.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import RiskClass as RiskClassDB


class EvidenceKind(str, Enum):
    LOG = "log"
    METRIC = "metric"
    DEPLOYMENT = "deployment"
    TOPOLOGY = "topology"
    HISTORICAL = "historical"


class Evidence(BaseModel):
    """One observed thing, with where it came from.

    An evidence item that cannot name its source and its window is not evidence.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    kind: EvidenceKind
    source: str = Field(description="provider + query, e.g. 'mock:query_logs(i-checkout-01)'")
    observed_at: datetime
    window: str
    excerpt: str
    interpretation: str
    synthetic: bool


class CausationStatus(str, Enum):
    CORRELATED_IN_TIME = "correlated_in_time"
    NOT_CORRELATED = "not_correlated"


class CorrelationFinding(BaseModel):
    """A deployment's proximity to the incident onset - and nothing more.

    Deliberately not a hypothesis: it carries a time delta and an explicit
    causation status that is never "confirmed". Correlation is not causation, and
    this type is where that rule lives.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: Literal["deployment_analysis"] = "deployment_analysis"
    deployment_id: str
    version: str
    deployed_at: datetime
    incident_onset: datetime
    delta_minutes: float
    causation_status: CausationStatus
    note: str
    evidence_id: str

    def to_hypothesis(self) -> "Hypothesis":
        raise TypeError(
            "A deployment correlation cannot become a root cause. Only the root-cause "
            "agent may produce a Hypothesis, and it must cite supporting evidence."
        )


class DeploymentAnalysis(BaseModel):
    """The deployment agent's whole output. Note the absence of `hypotheses`."""

    model_config = ConfigDict(extra="forbid")

    agent: Literal["deployment_analysis"] = "deployment_analysis"
    findings: list[CorrelationFinding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class Hypothesis(BaseModel):
    """A candidate root cause. Only the root-cause agent constructs these."""

    model_config = ConfigDict(extra="forbid")

    origin: Literal["root_cause_analysis"] = "root_cause_analysis"
    statement: str = Field(min_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[str] = Field(min_length=1)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    scoring_note: str = Field(description="how the confidence number was produced")


# The risk enum lives with the persistence layer so the agent contract and the
# approval table cannot drift apart.
RiskClass = RiskClassDB


class RemediationStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str
    target: str
    risk_class: RiskClass
    reversible: bool
    rationale: str


class RemediationPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[RemediationStep] = Field(min_length=1)
    requires_approval: bool
    highest_risk: RiskClass
    based_on_evidence_ids: list[str] = Field(default_factory=list)


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovered: bool
    criteria: list[dict[str, object]] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    note: str


class StepRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node: str
    duration_ms: float
    evidence_added: int = 0


class InvestigationReport(BaseModel):
    """Facts, inferences and unknowns, kept apart."""

    model_config = ConfigDict(extra="forbid")

    incident_id: str
    service_ref: str | None
    summary: str
    confirmed_facts: list[str] = Field(default_factory=list)
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    remediation: RemediationPlan | None = None
    verification: VerificationResult | None = None
    steps: list[StepRecord] = Field(default_factory=list)
    terminal_reason: str | None = None
    model_calls: int = 0
    synthetic_data: bool = True

    @property
    def top_hypothesis(self) -> Hypothesis | None:
        return max(self.hypotheses, key=lambda h: h.confidence) if self.hypotheses else None

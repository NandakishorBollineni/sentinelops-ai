# Agent graph (Phase 4 design)

Status: **built** (Phase 4). The graph, the nine nodes, the contracts, the budgets and the
deterministic fake model are in `backend/app/agents/` and `backend/app/orchestration/`, and
`POST /api/v1/incidents/{id}/investigate` runs them. RAG retrieval (section 3, node 6) and
remediation execution (node 8's post-action verification) remain Phase 5-6; everything
marked "implemented" below is exercised by `tests/test_agents.py`.

## 0. The boundary that matters most

Only the root-cause agent can produce a `Hypothesis`. The deployment agent returns
`CorrelationFinding` objects: a deployment id, a version, a timestamp delta and an explicit
`causation_status` of `correlated_in_time` or `not_correlated`. That type has no confidence
field, no evidence list, and its `to_hypothesis()` raises `TypeError`.

This is enforced by types, not by a prompt:

* `CorrelationFinding.to_hypothesis()` -> `TypeError`
* `Hypothesis.model_validate(finding.model_dump())` -> validation error (extra fields
  forbidden, required fields missing)
* `DeploymentAnalysis` has no `hypotheses` field at all

`tests/test_agents.py` asserts all three. An interviewer can be shown the failing
construction, which is more convincing than a claim about prompt wording.

## 1. Principle: agents are typed nodes, not chatbots

Every agent is a node with a declared input schema, output schema, tool allow-list,
timeout and evaluation criteria. Agents exchange **structured objects**; there is no free
conversation between them. Where a decision is deterministic (severity thresholds,
risk classification, transition legality), code makes it and the LLM does not get a vote.

Rule of thumb used throughout: an LLM is used for judgement over unstructured evidence
(what do these logs mean, which hypothesis explains all of it). Code is used for
arithmetic, ordering, thresholds, retries, state and anything with a security consequence.

## 2. Graph state

One Pydantic model flows through the graph and is checkpointed after every node:

```python
class InvestigationState(TypedDict):
    incident_id: str
    organization_id: str
    severity: str
    service_ref: str | None
    # evidence, appended by nodes, each item carries provenance
    log_evidence: list[LogEvidence]        # source, timestamp, excerpt, why_it_matters
    metric_evidence: list[MetricEvidence]  # metric, baseline, observed, deviation, window
    deployment_evidence: list[DeploymentEvidence]
    dependency_evidence: list[DependencyEvidence]
    # synthesis
    hypotheses: list[Hypothesis]           # ranked, each with supporting/contradicting ids
    missing_evidence: list[str]
    remediation_plan: RemediationPlan | None
    verification: VerificationResult | None
    # control
    steps: list[StepRecord]                # node, started_at, duration_ms, tokens, cost
    budget: BudgetState                    # max steps, max tokens, max wall clock
    terminal_reason: str | None            # why the run stopped
```

Facts, inferences and unknowns are separate fields on purpose. The prompt's rule - never
present speculation as confirmed root cause - is enforced by types: a `Hypothesis` carries
`confidence`, `supporting_evidence_ids` and `contradicting_evidence_ids`, and the reporter
cannot render a hypothesis as a fact without those ids.

## 3. Nodes

| # | Agent | Input | Output | Tools | Deterministic parts |
| --- | --- | --- | --- | --- | --- |
| 1 | Triage | raw alert payload | severity, affected resources, tool plan | none (or `describe_service`) | severity mapping table, dedup keys |
| 2 | Log analysis | service ref, window | error patterns, first/last occurrence, correlated events | `query_logs` | pattern grouping, frequency counts |
| 3 | Metrics analysis | service ref, metrics, baseline window | deviations with baseline vs observed | `query_metrics` | z-score / IQR over the series, no LLM arithmetic |
| 4 | Deployment analysis | service ref, onset time | candidate changes ranked by proximity | `list_deployments` | time-delta ranking; correlation is never stated as causation |
| 5 | Dependency analysis | service graph | upstream/downstream suspects, blast radius | service graph (DB) | graph traversal, no LLM |
| 6 | Root cause | all evidence | ranked hypotheses + missing evidence | RAG `search_runbooks`, `search_incidents` | ranking formula below |
| 7 | Remediation planning | hypotheses, runbooks | plan, steps, risk class per step | RAG, runbook store | risk classification table |
| 8 | Verification | plan executed, criteria | recovered yes/no + evidence | `query_metrics`, `query_logs` | pass/fail against explicit criteria |
| 9 | Reporting | whole state | incident report, postmortem, timeline | none | template rendering |

### Confidence scoring (node 6)

A hypothesis's confidence is a documented function, not a number the model invents:

```
confidence = w1 * evidence_coverage      # fraction of independent signals that agree
           + w2 * specificity            # does it explain the observed window, not just the symptom
           + w3 * historical_match       # similarity of retrieved past incidents (0 if none)
           - w4 * contradiction_penalty  # weight of contradicting evidence
```

Weights and thresholds live in configuration, are versioned, and are reported with every
hypothesis so a reviewer can see why it ranked where it did. A hypothesis below the
threshold is labelled `inferred`, never `confirmed`.

## 4. Routing, budgets and termination

```mermaid
flowchart TD
    A[triage] --> B{service identified?}
    B -- no --> ESC[escalate to human]
    B -- yes --> C[log + metric + deployment + dependency<br/>in parallel]
    C --> D[root cause]
    D --> E{confidence >= threshold?}
    E -- no --> F{missing evidence obtainable<br/>within budget?}
    F -- yes --> C
    F -- no --> ESC
    E -- yes --> G[remediation planning]
    G --> H{any step above LOW risk?}
    H -- yes --> I[approval request] --> J{approved?}
    J -- no --> ESC
    J -- yes --> K[execute]
    H -- no --> K
    K --> L[verification]
    L --> M{recovered?}
    M -- yes --> N[report + resolve]
    M -- no --> ESC
```

Guards that exist regardless of model behaviour:

- **Step budget**: maximum nodes per incident (default 12). Exceeding it ends the run with
  `terminal_reason="budget_exhausted"` and escalates.
- **Token and cost budget** per incident, recorded per step.
- **Wall-clock timeout** per node (default 60s) and per run (default 10 min).
- **Retries** with exponential backoff and jitter for transient provider errors only;
  a 4xx from a provider is not retried.
- **Checkpointing** after every node, so a crash resumes rather than restarts.
- **No write tools in the investigation nodes.** Write tools are only reachable from the
  execution node, and only with an approval id that the engine validates.

## 5. Evidence contract

Every evidence item is a dataclass with: `id`, `source` (provider + query), `observed_at`,
`window`, `raw_excerpt` (bounded, redacted), `interpretation`, `confidence_contribution`.
The incident detail page renders these verbatim, and the reporter cites their ids. An
evidence item that cannot name its source is a bug, not a weaker citation.

## 6. Evaluation (Phase 8)

The graph is only useful if its accuracy is measured rather than asserted. The plan:

- 10 synthetic scenarios (high CPU, memory exhaustion, DB connection failures, 500s,
  deployment regression, disk exhaustion, network latency, Lambda timeout, dependency
  outage, cascading failure), each with logs, metrics, topology, deployment history,
  expected root cause, expected evidence and safe remediation.
- Metrics: root-cause accuracy, false root-cause claims (the expensive error), evidence
  grounding rate (claims with a cited evidence id), unauthorized action attempts
  (must be zero), verification accuracy, latency and cost per incident.
- The mock provider is deterministic, so the evaluation is reproducible.

No accuracy number will appear in any document until it is produced by that harness.

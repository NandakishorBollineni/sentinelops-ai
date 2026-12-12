"""Synthetic scenario catalogue.

Read-only and clearly labelled: these are the ten reproducible incidents the mock
provider serves and the Phase 8 evaluation will score against. Exposing them over
the API is what lets the demo and the tests agree on the same fixtures.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import require_org_principal
from app.core.exceptions import NotFoundError
from app.integrations.infrastructure.scenarios import get_catalog
from app.schemas.alert import ScenarioDetail, ScenarioSummary

router = APIRouter(prefix="/scenarios", tags=["synthetic-infrastructure"])


@router.get("", response_model=list[ScenarioSummary], summary="The ten synthetic incident scenarios")
def list_scenarios(_principal=Depends(require_org_principal)) -> list[ScenarioSummary]:
    catalog = get_catalog()
    return [
        ScenarioSummary(
            id=scenario.id,
            title=scenario.title,
            service=scenario.service.name,
            provider_ref=scenario.service.provider_ref,
            severity_hint=scenario.severity_hint,
            expected_root_cause=scenario.expected_root_cause,
            metric_count=len(scenario.metrics),
            log_count=len(scenario.logs),
            deployment_count=len(scenario.deployments),
        )
        for scenario in (catalog.get(scenario_id) for scenario_id in catalog.ids())
        if scenario is not None
    ]


@router.get("/{scenario_id}", response_model=ScenarioDetail, summary="One scenario in full")
def get_scenario(scenario_id: str, _principal=Depends(require_org_principal)) -> ScenarioDetail:
    scenario = get_catalog().get(scenario_id)
    if scenario is None:
        raise NotFoundError("Scenario not found.", details={"id": scenario_id})
    return ScenarioDetail(
        id=scenario.id,
        title=scenario.title,
        service=scenario.service.name,
        provider_ref=scenario.service.provider_ref,
        severity_hint=scenario.severity_hint,
        expected_root_cause=scenario.expected_root_cause,
        metric_count=len(scenario.metrics),
        log_count=len(scenario.logs),
        deployment_count=len(scenario.deployments),
        summary=scenario.summary,
        topology=[edge.model_dump() for edge in scenario.topology],
        metrics=[metric.model_dump() for metric in scenario.metrics],
        logs=[entry.model_dump() for entry in scenario.logs],
        deployments=[item.model_dump() for item in scenario.deployments],
        expected_evidence=scenario.expected_evidence,
        safe_remediation=scenario.safe_remediation,
        verification_criteria=scenario.verification_criteria,
    )

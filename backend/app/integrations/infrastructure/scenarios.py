"""Synthetic incident scenarios.

The ten scenarios from the product spec, stored as data under
`data/synthetic_incidents/` so the mock provider, the future agents and the Phase 8
evaluation all read the same definitions. Each one carries what a real investigation
needs: telemetry, topology, deployment history, the root cause that is actually true,
the evidence that proves it, a safe remediation and the criteria for calling it fixed.

Nothing here claims to be real AWS data. Every read from a scenario is labelled
synthetic by the provider.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

def default_scenario_dir() -> Path:
    """Where the scenario catalog lives.

    A local checkout resolves it from the source tree (repo/data/synthetic_incidents).
    A container does not have that tree, so the image copies the catalog next to the
    application and points SENTINELOPS_SCENARIO_DIR at it.
    """
    override = os.environ.get("SENTINELOPS_SCENARIO_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[4] / "data" / "synthetic_incidents"


SCENARIO_DIR = default_scenario_dir()


class ScenarioError(RuntimeError):
    pass


class TopologyEdge(BaseModel):
    upstream: str
    downstream: str
    kind: Literal["http", "database", "queue", "cache", "lambda"]


class ScenarioService(BaseModel):
    name: str
    provider_ref: str
    environment: str = "production"
    tier: Literal["critical", "high", "medium", "low"] = "high"
    owner_team: str | None = None


class ScenarioMetric(BaseModel):
    metric: str
    unit: str
    baseline: float
    peak: float
    #: how the value moves across the window: steady -> ramp -> recovery
    shape: Literal["steady", "ramp", "spike", "decay"] = "ramp"


class ScenarioLog(BaseModel):
    offset_minutes: int = Field(description="minutes before the incident onset")
    level: Literal["debug", "info", "warning", "error", "critical"]
    message: str


class ScenarioDeployment(BaseModel):
    hours_before: int
    version: str
    change_summary: str
    deployed_by: str = "ci-pipeline"


class Scenario(BaseModel):
    id: str
    title: str
    summary: str
    severity_hint: Literal["sev1", "sev2", "sev3", "sev4"]
    service: ScenarioService
    topology: list[TopologyEdge] = Field(default_factory=list)
    metrics: list[ScenarioMetric]
    logs: list[ScenarioLog]
    deployments: list[ScenarioDeployment] = Field(default_factory=list)
    expected_root_cause: str
    expected_evidence: list[str]
    safe_remediation: str
    verification_criteria: list[str]


@dataclass(frozen=True)
class ScenarioCatalog:
    scenarios: dict[str, Scenario]
    by_ref: dict[str, str]

    def get(self, scenario_id: str) -> Scenario | None:
        return self.scenarios.get(scenario_id)

    def for_ref(self, provider_ref: str) -> Scenario | None:
        scenario_id = self.by_ref.get(provider_ref)
        return self.scenarios.get(scenario_id) if scenario_id else None

    def ids(self) -> list[str]:
        return sorted(self.scenarios)

    def __len__(self) -> int:
        return len(self.scenarios)


def load_catalog(directory: Path | None = None) -> ScenarioCatalog:
    directory = directory or default_scenario_dir()
    if not directory.is_dir():
        raise ScenarioError(f"scenario directory not found: {directory}")

    scenarios: dict[str, Scenario] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ScenarioError(f"{path.name} is not valid JSON: {exc}") from exc
        try:
            scenario = Scenario.model_validate(payload)
        except ValidationError as exc:
            # Fail loudly: a malformed scenario silently skipped is a scenario
            # that will be reported as "not reproducible" later.
            raise ScenarioError(f"{path.name} is not a valid scenario: {exc}") from exc
        if scenario.id != path.stem:
            raise ScenarioError(f"{path.name} declares id '{scenario.id}'; the filename must match")
        if scenario.id in scenarios:
            raise ScenarioError(f"duplicate scenario id {scenario.id}")
        scenarios[scenario.id] = scenario

    by_ref: dict[str, str] = {}
    for scenario in scenarios.values():
        ref = scenario.service.provider_ref
        if ref in by_ref:
            raise ScenarioError(f"provider_ref {ref} is used by two scenarios")
        by_ref[ref] = scenario.id

    return ScenarioCatalog(scenarios=scenarios, by_ref=by_ref)


@lru_cache
def get_catalog() -> ScenarioCatalog:
    return load_catalog()

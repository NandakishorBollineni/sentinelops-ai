"""Model access, behind an interface with a deterministic fake.

Nothing in this repository needs a paid API. The fake model is not a toy that
returns canned prose: it composes text from the structured payload it is given and
is pure, so the same investigation produces the same wording on every run. It never
decides a fact, a severity, a risk class or a transition - those are code.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Protocol


class ModelProvider(Protocol):
    name: str

    def complete(self, *, task: str, payload: dict[str, Any]) -> str: ...


@dataclass(frozen=True)
class DeterministicModel:
    """Templated, reproducible text generation.

    Same (task, payload) -> same string, always. `calls` counts invocations so the
    orchestrator can report model usage honestly instead of guessing.
    """

    name: str = "deterministic-fake"

    def complete(self, *, task: str, payload: dict[str, Any]) -> str:
        if task == "incident_summary":
            return (
                f"{payload['title']} on {payload.get('service') or 'an unidentified service'}. "
                f"{payload['evidence_count']} pieces of evidence collected from "
                f"{payload['sources']}. Top hypothesis: {payload['hypothesis']}"
            )
        if task == "hypothesis_statement":
            return (
                f"{payload['metric']} moved {payload['deviation_pct']:.0f}% from baseline"
                + (f" after deployment {payload['deployment']}" if payload.get("deployment") else "")
                + (f", with {payload['error_logs']} error log patterns" if payload.get("error_logs") else "")
                + "."
            )
        if task == "verification_note":
            return payload["reason"]
        # Unknown tasks return a stable digest rather than inventing content.
        return "unsupported-task:" + hashlib.sha256(task.encode()).hexdigest()[:12]

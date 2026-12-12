"""The incident lifecycle, as data.

Keeping transitions in one table means the API, the future agents and the tests
all read the same rules. Anything not listed here is rejected, so a bug in an
agent cannot invent a path from DETECTED straight to RESOLVED.
"""

from __future__ import annotations

from app.core.exceptions import InvalidTransitionError
from app.models.enums import IncidentStatus as S

#: forward path plus the escape hatches the prompt asks for (ESCALATED, FAILED,
#: REOPENED). Every state also documents what it means operationally.
TRANSITIONS: dict[S, frozenset[S]] = {
    S.DETECTED: frozenset({S.TRIAGING, S.ESCALATED, S.FAILED}),
    S.TRIAGING: frozenset({S.INVESTIGATING, S.ESCALATED, S.FAILED}),
    S.INVESTIGATING: frozenset({S.ROOT_CAUSE_IDENTIFIED, S.TRIAGING, S.ESCALATED, S.FAILED}),
    S.ROOT_CAUSE_IDENTIFIED: frozenset({S.REMEDIATION_PROPOSED, S.INVESTIGATING, S.ESCALATED, S.FAILED}),
    S.REMEDIATION_PROPOSED: frozenset({S.AWAITING_APPROVAL, S.ESCALATED, S.FAILED}),
    S.AWAITING_APPROVAL: frozenset({S.EXECUTING, S.REMEDIATION_PROPOSED, S.ESCALATED, S.FAILED}),
    S.EXECUTING: frozenset({S.VERIFYING, S.ESCALATED, S.FAILED}),
    # Verification can fail: that goes back to investigating, never to resolved.
    S.VERIFYING: frozenset({S.RESOLVED, S.INVESTIGATING, S.ESCALATED, S.FAILED}),
    S.RESOLVED: frozenset({S.REOPENED}),
    S.ESCALATED: frozenset({S.TRIAGING, S.INVESTIGATING, S.FAILED, S.RESOLVED}),
    S.FAILED: frozenset({S.REOPENED}),
    S.REOPENED: frozenset({S.TRIAGING, S.INVESTIGATING, S.ESCALATED, S.FAILED}),
}

TERMINAL_STATUSES = frozenset({S.RESOLVED, S.FAILED})

STATUS_DESCRIPTIONS: dict[S, str] = {
    S.DETECTED: "Alert accepted and stored; nothing has looked at it yet.",
    S.TRIAGING: "Severity, urgency and affected resources are being decided.",
    S.INVESTIGATING: "Telemetry collection and evidence gathering in progress.",
    S.ROOT_CAUSE_IDENTIFIED: "A hypothesis is ranked above the alternatives with evidence behind it.",
    S.REMEDIATION_PROPOSED: "A plan exists and has been risk-classified.",
    S.AWAITING_APPROVAL: "Waiting on a human with the right role to approve or reject.",
    S.EXECUTING: "An approved action is running.",
    S.VERIFYING: "Post-action telemetry is being checked before claiming recovery.",
    S.RESOLVED: "Verification passed. Only reachable from VERIFYING or ESCALATED.",
    S.ESCALATED: "Handed to a human out of band (page, war room, vendor).",
    S.FAILED: "Investigation or remediation failed and is not being retried automatically.",
    S.REOPENED: "A resolved or failed incident is live again.",
}


def allowed_transitions(current: IncidentStatus) -> list[IncidentStatus]:
    return sorted(TRANSITIONS.get(current, frozenset()), key=lambda s: s.value)


def can_transition(current: IncidentStatus, target: IncidentStatus) -> bool:
    return target in TRANSITIONS.get(current, frozenset())


def assert_transition(current: IncidentStatus, target: IncidentStatus) -> None:
    if current == target:
        raise InvalidTransitionError(
            f"Incident is already in {current.value}.",
            details={"from": current.value, "to": target.value},
        )
    if not can_transition(current, target):
        raise InvalidTransitionError(
            f"Cannot move an incident from {current.value} to {target.value}.",
            details={
                "from": current.value,
                "to": target.value,
                "allowed": [s.value for s in allowed_transitions(current)],
            },
        )

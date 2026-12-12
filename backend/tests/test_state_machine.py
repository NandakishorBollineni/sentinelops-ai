"""Pure state-machine tests: no HTTP, no database."""

from __future__ import annotations

import pytest

from app.core.exceptions import InvalidTransitionError
from app.models.enums import IncidentStatus as S
from app.services.incident_state_machine import (
    TRANSITIONS,
    allowed_transitions,
    assert_transition,
    can_transition,
)


def test_every_status_has_a_transition_entry():
    assert set(TRANSITIONS) == set(S)


def test_resolved_and_failed_are_only_reopenable():
    assert allowed_transitions(S.RESOLVED) == [S.REOPENED]
    assert allowed_transitions(S.FAILED) == [S.REOPENED]


def test_detected_cannot_reach_resolved_directly():
    assert not can_transition(S.DETECTED, S.RESOLVED)
    with pytest.raises(InvalidTransitionError):
        assert_transition(S.DETECTED, S.RESOLVED)


def test_no_self_transitions():
    for status in S:
        assert not can_transition(status, status)
        with pytest.raises(InvalidTransitionError):
            assert_transition(status, status)


def test_transition_graph_has_no_unreachable_states():
    reachable = {S.DETECTED}
    frontier = [S.DETECTED]
    while frontier:
        current = frontier.pop()
        for target in TRANSITIONS[current]:
            if target not in reachable:
                reachable.add(target)
                frontier.append(target)
    assert reachable == set(S), f"unreachable: {set(S) - reachable}"

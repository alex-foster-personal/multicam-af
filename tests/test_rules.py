"""Decision rules: which camera, and how far to push in."""

from __future__ import annotations

import pytest

from rules import frontalness, pick_camera, zoom_at

HOLD_S = 1.2
MARGIN = 0.15


def _pick(scores: dict[str, float | None], current: str, since: float = 10.0) -> str:
    return pick_camera(scores, current, since, HOLD_S, MARGIN)


def test_face_on_scores_one_and_profile_scores_zero() -> None:
    assert frontalness(0.0, 50.0, 100.0) == pytest.approx(1.0)
    assert frontalness(0.0, 0.0, 100.0) == pytest.approx(0.0)
    assert frontalness(0.0, 75.0, 100.0) == pytest.approx(0.5)


def test_coincident_face_edges_raise() -> None:
    with pytest.raises(ValueError):
        frontalness(10.0, 10.0, 10.0)


def test_switches_to_the_camera_being_faced() -> None:
    assert _pick({"left": 0.3, "right": 0.9}, "left") == "right"


def test_stays_when_the_current_camera_is_already_best() -> None:
    assert _pick({"left": 0.9, "right": 0.3}, "left") == "left"


def test_no_switch_inside_the_hold_window() -> None:
    assert _pick({"left": 0.3, "right": 0.9}, "left", since=0.5) == "left"


def test_no_switch_when_the_lead_is_under_the_margin() -> None:
    assert _pick({"left": 0.80, "right": 0.90}, "left") == "left"


def test_lead_exactly_at_the_margin_switches() -> None:
    assert _pick({"left": 0.5, "right": 0.65}, "left") == "right"


def test_no_face_anywhere_keeps_the_current_camera() -> None:
    assert _pick({"left": None, "right": None}, "left") == "left"


def test_face_lost_on_current_camera_switches_to_one_that_sees_it() -> None:
    assert _pick({"left": None, "right": 0.2}, "left") == "right"


def test_glance_back_and_forth_does_not_flicker() -> None:
    """Scores wobbling by less than the margin must never produce a cut."""
    current: str = "left"
    for wobble in (0.05, -0.05, 0.10, -0.10, 0.14):
        current = _pick({"left": 0.7, "right": 0.7 + wobble}, current)
    assert current == "left"


def test_zoom_starts_at_one_and_ends_at_max() -> None:
    assert zoom_at(0.0, 4.0, 1.12) == pytest.approx(1.0)
    assert zoom_at(4.0, 4.0, 1.12) == pytest.approx(1.12)
    assert zoom_at(99.0, 4.0, 1.12) == pytest.approx(1.12)
    assert 1.0 < zoom_at(2.0, 4.0, 1.12) < 1.12

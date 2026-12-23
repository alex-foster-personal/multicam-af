"""Pure decision rules for the multicam auto-director. No IO, no OBS, no camera.

switcher.py and tests/test_rules.py both import these, so the live loop and the
tests cannot drift apart.
"""

from __future__ import annotations


def frontalness(left_edge_x: float, nose_x: float, right_edge_x: float) -> float:
    """1.0 when the nose sits midway between the face edges, 0.0 at full profile."""
    to_left: float = abs(nose_x - left_edge_x)
    to_right: float = abs(right_edge_x - nose_x)
    width: float = to_left + to_right
    if width == 0:
        raise ValueError("face edges coincide, cannot score frontalness")
    return 1.0 - abs(to_left - to_right) / width


def pick_camera(
    scores: dict[str, float | None],
    current: str,
    seconds_since_switch: float,
    hold_s: float,
    margin: float,
) -> str:
    """The camera that should be live. A score of None means no face was seen there."""
    seen: dict[str, float] = {cam: s for cam, s in scores.items() if s is not None}
    if not seen:
        return current
    best: str = max(seen, key=lambda cam: seen[cam])
    if best == current:
        return current
    elif seconds_since_switch < hold_s:
        return current
    elif current in seen and seen[best] < seen[current] + margin:
        return current
    return best


def zoom_at(elapsed_s: float, push_s: float, max_zoom: float) -> float:
    """Push-in zoom factor: 1.0 at the cut, easing to max_zoom after push_s."""
    if push_s <= 0:
        raise ValueError(f"push_s must be positive, got {push_s}")
    progress: float = min(max(elapsed_s / push_s, 0.0), 1.0)
    eased: float = progress * progress * (3.0 - 2.0 * progress)
    return 1.0 + (max_zoom - 1.0) * eased

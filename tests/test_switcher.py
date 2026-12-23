"""The live loop, driven against a fake OBS."""

from __future__ import annotations

from pathlib import Path

from switcher import Overrides, Switcher

LEFT, RIGHT, SLIDES = "cam: left", "cam: right", "Slides"


class FakeProgram:
    def __init__(self, live: str) -> None:
        self.live = live
        self.zooms: list[tuple[str, float]] = []

    def live_scene(self) -> str:
        return self.live

    def cut_to(self, scene: str) -> None:
        self.live = scene

    def set_zoom(self, scene: str, zoom: float) -> None:
        self.zooms.append((scene, zoom))


def _rig(tmp_path: Path, live: str, **scores: float | None):
    obs = FakeProgram(live)
    faces: dict[str, float | None] = {LEFT: scores.get("left"), RIGHT: scores.get("right")}
    overrides = Overrides(tmp_path / "state")
    switcher = Switcher(obs, [LEFT, RIGHT], faces.__getitem__, overrides, lambda line: None)
    return obs, faces, overrides, switcher


def test_startup_on_a_regular_scene_cuts_to_the_faced_camera(tmp_path: Path) -> None:
    obs, _, _, switcher = _rig(tmp_path, SLIDES, left=0.3, right=0.9)
    switcher.step(100.0)
    assert obs.live == RIGHT
    assert all(scene != SLIDES for scene, _ in obs.zooms)


def test_startup_on_a_regular_scene_waits_for_a_face(tmp_path: Path) -> None:
    obs, faces, _, switcher = _rig(tmp_path, SLIDES)
    switcher.step(100.0)
    assert obs.live == SLIDES
    faces[LEFT] = 0.8
    switcher.step(100.2)
    assert obs.live == LEFT


def test_follows_the_face_after_the_hold(tmp_path: Path) -> None:
    obs, faces, _, switcher = _rig(tmp_path, SLIDES, left=0.9, right=0.2)
    switcher.step(100.0)
    faces.update({LEFT: 0.2, RIGHT: 0.9})
    switcher.step(100.5)
    assert obs.live == LEFT
    switcher.step(101.5)
    assert obs.live == RIGHT


def test_manual_cut_to_a_regular_scene_is_never_taken_back(tmp_path: Path) -> None:
    obs, _, _, switcher = _rig(tmp_path, LEFT, left=0.9, right=0.2)
    switcher.step(100.0)
    obs.live = SLIDES
    for now in (101.0, 110.0, 130.0, 500.0):
        switcher.step(now)
        assert obs.live == SLIDES
    assert all(scene != SLIDES for scene, _ in obs.zooms)


def test_a_manual_cut_before_any_face_is_seen_is_never_taken_back(tmp_path: Path) -> None:
    obs, faces, _, switcher = _rig(tmp_path, SLIDES)
    switcher.step(100.0)
    obs.live = "Be right back"
    switcher.step(101.0)
    faces[LEFT] = 0.9
    switcher.step(500.0)
    assert obs.live == "Be right back"


def test_auto_takes_over_from_a_regular_scene_again(tmp_path: Path) -> None:
    obs, _, overrides, switcher = _rig(tmp_path, LEFT, left=0.9, right=0.2)
    switcher.step(100.0)
    obs.live = SLIDES
    switcher.step(101.0)
    overrides.request_auto()
    switcher.step(103.0)
    assert obs.live == LEFT


def test_manual_cut_to_a_camera_holds_pushes_in_then_releases(tmp_path: Path) -> None:
    obs, _, _, switcher = _rig(tmp_path, LEFT, left=0.9, right=0.2)
    switcher.step(100.0)
    obs.live = RIGHT
    switcher.step(101.0)
    switcher.step(110.0)
    assert obs.live == RIGHT
    assert obs.zooms[-1] == (RIGHT, 1.12)
    switcher.step(122.0)
    assert obs.live == LEFT


def test_a_second_manual_cut_during_a_hold_wins(tmp_path: Path) -> None:
    obs, _, _, switcher = _rig(tmp_path, LEFT, left=0.9, right=0.2)
    switcher.step(100.0)
    obs.live = RIGHT
    switcher.step(101.0)
    obs.live = SLIDES
    switcher.step(102.0)
    assert obs.live == SLIDES


def test_force_from_another_process_is_obeyed(tmp_path: Path) -> None:
    obs, _, overrides, switcher = _rig(tmp_path, LEFT, left=0.9, right=0.2)
    switcher.step(100.0)
    overrides.write(RIGHT, 101.0, 20.0)
    obs.cut_to(RIGHT)
    switcher.step(101.2)
    assert obs.live == RIGHT
    assert overrides.read(101.2)["since"] == 101.0


def test_a_manual_cut_made_while_scoring_is_not_overwritten(tmp_path: Path) -> None:
    obs = FakeProgram(LEFT)

    pressed: list[bool] = []

    def score(camera: str) -> float:
        if not pressed:
            obs.live = SLIDES  # someone presses a hotkey once, mid-step
            pressed.append(True)
        return 0.9 if camera == RIGHT else 0.2

    switcher = Switcher(obs, [LEFT, RIGHT], score, Overrides(tmp_path), lambda line: None)
    switcher.step(100.0)
    switcher.step(100.2)
    assert obs.live == SLIDES

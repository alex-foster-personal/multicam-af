"""The auto-director's state machine. It talks to OBS only through the object it is given."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from rules import pick_camera, zoom_at


@dataclass(frozen=True)
class Timing:
    hold_s: float = 1.2
    margin: float = 0.15
    manual_hold_s: float = 20.0
    push_s: float = 4.0
    push_max_zoom: float = 1.12


class Program(Protocol):
    def live_scene(self) -> str: ...
    def cut_to(self, scene: str) -> None: ...
    def set_zoom(self, scene: str, zoom: float) -> None: ...


class Overrides:
    """Files through which `force` and `auto` reach a `run` in another process."""

    def __init__(self, state_dir: Path) -> None:
        self.override_file: Path = state_dir / "override.json"
        self.auto_file: Path = state_dir / "auto-requested"

    def read(self, now: float) -> dict | None:
        try:
            override: dict = json.loads(self.override_file.read_text())
        except FileNotFoundError:  # no hold, or `auto` has just removed it
            return None
        return override if override["until"] > now else None

    def write(self, scene: str, now: float, seconds: float) -> None:
        self.override_file.parent.mkdir(parents=True, exist_ok=True)
        partial: Path = self.override_file.with_suffix(".partial")
        partial.write_text(json.dumps({"scene": scene, "since": now, "until": now + seconds}))
        partial.replace(self.override_file)

    def request_auto(self) -> None:
        self.override_file.parent.mkdir(parents=True, exist_ok=True)
        self.override_file.unlink(missing_ok=True)
        self.auto_file.touch()

    def take_auto_request(self) -> bool:
        requested: bool = self.auto_file.exists()
        self.auto_file.unlink(missing_ok=True)
        return requested


class Switcher:
    def __init__(
        self,
        obs: Program,
        cameras: list[str],
        score: Callable[[str], float | None],
        overrides: Overrides,
        log: Callable[[str], None],
        timing: Timing = Timing(),
    ) -> None:
        self.obs = obs
        self.cameras = cameras
        self.score = score
        self.overrides = overrides
        self.log = log
        self.timing = timing
        overrides.take_auto_request()  # left over from before this run
        self.expected: str = obs.live_scene()
        # True while we may cut away from a scene that is not a camera: at startup
        # and after `auto`, never after someone picked that scene by hand.
        self.may_take_over: bool = True
        self.last_cut_at: float = 0.0

    def step(self, now: float) -> None:
        live: str = self.obs.live_scene()
        if self.overrides.take_auto_request():
            self.may_take_over = True
            self.expected = live
        override: dict | None = self.overrides.read(now)
        if live != self.expected and (override is None or live != override["scene"]):
            self.overrides.write(live, now, self.timing.manual_hold_s)
            override = self.overrides.read(now)
            self.may_take_over = False
            self.log(f"manual cut to {live}, holding {self.timing.manual_hold_s:.0f}s")

        if override is not None:
            self._hold(live, override, now)
        elif live in self.cameras or self.may_take_over:
            self._direct(live, now)
        else:
            self.expected = live

    def _hold(self, live: str, override: dict, now: float) -> None:
        scene: str = override["scene"]
        if live != scene:
            self.obs.cut_to(scene)
        # Only camera scenes are ours to resize. Any other scene keeps its layout.
        if scene in self.cameras:
            zoom: float = zoom_at(now - override["since"], self.timing.push_s, self.timing.push_max_zoom)
            self.obs.set_zoom(scene, zoom)
        self.expected = scene
        self.last_cut_at = now

    def _direct(self, live: str, now: float) -> None:
        scores: dict[str, float | None] = {camera: self.score(camera) for camera in self.cameras}
        choice: str = pick_camera(scores, live, now - self.last_cut_at, self.timing.hold_s, self.timing.margin)
        if live in self.cameras:
            self.may_take_over = False
            self.obs.set_zoom(live, 1.0)
        if choice != live:
            if self.obs.live_scene() != live:
                # Someone cut while the cameras were being scored. Leave it, so
                # the next step sees it as the manual cut it is.
                self.expected = live
                return
            self.obs.set_zoom(choice, 1.0)
            self.obs.cut_to(choice)
            self.last_cut_at = now
            rounded = {camera: None if s is None else round(s, 2) for camera, s in scores.items()}
            self.log(f"cut {live} -> {choice} scores={rounded}")
        self.expected = choice

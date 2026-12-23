"""`setup` and `force` name matching, against a fake OBS."""

from __future__ import annotations

import argparse

import pytest

import director


class FakeObs(director.Obs):
    def __init__(self, devices: list[tuple[str, str]], fail_device: str | None = None) -> None:
        self.devices = devices
        self.fail_device = fail_device
        self.scene_items: dict[str, list[str]] = {"Scene": []}
        self.virtual_camera = False

    def call(self, request: str, data: dict | None = None) -> dict:
        data = data or {}
        if request == "GetInputKindList":
            return {"inputKinds": ["macos-avcapture"]}
        if request == "GetSceneList":
            return {"scenes": [{"sceneName": name} for name in self.scene_items]}
        if request == "CreateScene":
            assert data["sceneName"] not in self.scene_items
            self.scene_items[data["sceneName"]] = []
        elif request == "RemoveScene":
            del self.scene_items[data["sceneName"]]
        elif request == "CreateInput":
            if data.get("inputSettings", {}).get("device") == self.fail_device and self.fail_device:
                raise RuntimeError("refused")
            self.scene_items[data["sceneName"]].append(data["inputName"])
        elif request == "RemoveInput":
            for items in self.scene_items.values():
                if data["inputName"] in items:
                    items.remove(data["inputName"])
        elif request == "GetInputPropertiesListPropertyItems":
            return {"propertyItems": [{"itemName": n, "itemValue": v} for n, v in self.devices]}
        elif request == "GetSceneItemList":
            return {"sceneItems": []}
        elif request == "GetVideoSettings":
            return {"baseWidth": 1920, "baseHeight": 1080}
        elif request == "GetVirtualCamStatus":
            return {"outputActive": self.virtual_camera}
        elif request == "StartVirtualCam":
            self.virtual_camera = True
        return {}


DEVICES = [("", ""), ("Example Cam", "id-1"), ("Example Cam", "id-2"), ("OBS Virtual Camera", "id-3")]


def test_setup_makes_one_scene_per_camera_and_can_run_twice() -> None:
    obs = FakeObs(DEVICES)
    director.setup(obs)
    director.setup(obs)
    assert obs.camera_scenes() == ["cam: Example Cam", "cam: Example Cam (2)"]
    assert director.CFG.PROBE_SCENE not in obs.scene_items
    assert obs.virtual_camera


def test_setup_leaves_no_empty_scene_when_a_camera_fails() -> None:
    obs = FakeObs(DEVICES, fail_device="id-2")
    with pytest.raises(RuntimeError):
        director.setup(obs)
    assert obs.camera_scenes() == ["cam: Example Cam"]


def test_force_prefers_an_exact_name_and_rejects_ambiguity() -> None:
    cameras = ["cam: Example Cam", "cam: Example Cam (2)"]
    assert director._scene_for(cameras, "example cam") == "cam: Example Cam"
    assert director._scene_for(cameras, "(2)") == "cam: Example Cam (2)"
    with pytest.raises(SystemExit):
        director._scene_for(cameras, "example")


@pytest.mark.parametrize("seconds", [0.0, -1.0, float("nan"), float("inf")])
def test_force_rejects_a_hold_that_is_not_a_positive_number(seconds: float, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(director, "Obs", lambda: pytest.fail("OBS was contacted"))
    with pytest.raises(SystemExit, match="--seconds"):
        director.cmd_force(argparse.Namespace(camera="example", seconds=seconds))

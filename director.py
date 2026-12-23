#!/usr/bin/env -S uv run --script
# /// script
# requires-python = "==3.11.*"
# dependencies = [
#   "obsws-python>=1.7",
#   "mediapipe==0.10.21",
#   "numpy<2",
# ]
# ///
"""multicam-af: the camera you are facing goes live in OBS's virtual camera.

Zoom or Meet selects "OBS Virtual Camera" once. Everything that feeds it is
chosen here, outside the call, so the call never sees a device change.

    uv run director.py doctor | setup | run | force <camera> | auto | status | scores
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import math
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from rules import frontalness
from switcher import Overrides, Switcher, Timing

# cv2, mediapipe, numpy and obsws_python are imported where they are used, so the
# tests can import this file without installing them.


@dataclass(frozen=True)
class Config:
    OBS_HOST: str = "127.0.0.1"
    OBS_SOCKET_CONFIG: Path = Path.home() / "Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json"
    SCENE_PREFIX: str = "cam: "
    PROBE_SCENE: str = "multicam-af-probe"
    CAPTURE_KIND: str = "macos-avcapture"
    OWN_OUTPUT_DEVICE: str = "OBS Virtual Camera"
    POLL_HZ: float = 5.0
    SHOT_WIDTH: int = 320
    STATE_DIR: Path = Path.home() / ".local/state/multicam-af"
    LOG_FILE: Path = Path.home() / "Library/Logs/io.github.alex-foster-personal.multicam-af.log"
    FACE_LEFT_EDGE: int = 234
    FACE_RIGHT_EDGE: int = 454
    FACE_NOSE_TIP: int = 1


CFG = Config()
TIMING = Timing()


# ----- OBS -----------------------------------------------------------------


class Obs:
    def __init__(self) -> None:
        import obsws_python
        from obsws_python.error import OBSSDKError
        from websocket import WebSocketException

        # Failures are reported by this tool; the library would also print each one.
        logging.getLogger("obsws_python").setLevel(logging.CRITICAL + 1)
        how_to_enable: str = "In OBS open Tools > WebSocket Server Settings, enable the server and press OK."
        if not CFG.OBS_SOCKET_CONFIG.exists():
            raise SystemExit(f"[ERROR] {CFG.OBS_SOCKET_CONFIG} is missing. {how_to_enable}")
        socket_config: dict = json.loads(CFG.OBS_SOCKET_CONFIG.read_text())
        if not socket_config["server_enabled"]:
            raise SystemExit(f"[ERROR] the OBS WebSocket server is disabled. {how_to_enable}")
        try:
            self.client = obsws_python.ReqClient(
                host=CFG.OBS_HOST,
                port=socket_config["server_port"],
                password=socket_config["server_password"],
                timeout=5,
            )
        except (OSError, ValueError, WebSocketException, OBSSDKError) as error:
            raise SystemExit(f"[ERROR] cannot connect to OBS on port {socket_config['server_port']}: {error}") from error

    def call(self, request: str, data: dict | None = None) -> dict:
        from obsws_python.error import OBSSDKTimeoutError
        from websocket import WebSocketException

        try:
            return self.client.send(request, data, raw=True) or {}
        except (OSError, ValueError, WebSocketException, OBSSDKTimeoutError) as error:
            raise SystemExit(f"[ERROR] lost the connection to OBS during {request}: {error}") from error

    def scenes(self) -> list[str]:
        return [s["sceneName"] for s in self.call("GetSceneList")["scenes"]]

    def camera_scenes(self) -> list[str]:
        return [name for name in self.scenes() if name.startswith(CFG.SCENE_PREFIX)]

    def live_scene(self) -> str:
        return self.call("GetCurrentProgramScene")["sceneName"]

    def cut_to(self, scene: str) -> None:
        self.call("SetCurrentProgramScene", {"sceneName": scene})

    def set_zoom(self, scene: str, zoom: float) -> None:
        video: dict = self.call("GetVideoSettings")
        width, height = video["baseWidth"], video["baseHeight"]
        for item in self.call("GetSceneItemList", {"sceneName": scene})["sceneItems"]:
            self.call(
                "SetSceneItemTransform",
                {
                    "sceneName": scene,
                    "sceneItemId": item["sceneItemId"],
                    "sceneItemTransform": {
                        "alignment": 0,
                        "positionX": width / 2,
                        "positionY": height / 2,
                        "boundsType": "OBS_BOUNDS_SCALE_OUTER",
                        "boundsAlignment": 0,
                        "boundsWidth": width * zoom,
                        "boundsHeight": height * zoom,
                    },
                },
            )


# ----- face ----------------------------------------------------------------


@contextmanager
def face_scorer(obs: Obs, warn: Callable[[str], None]) -> Iterator[Callable[[str], float | None]]:
    """Yields scene -> how face-on the face is there, or None if no face was seen."""
    import cv2
    import mediapipe
    import numpy
    from obsws_python.error import OBSSDKRequestError

    failing: set[str] = set()

    # static_image_mode: successive frames come from different cameras, so the
    # position of a face in one frame says nothing about the next.
    with mediapipe.solutions.face_mesh.FaceMesh(static_image_mode=True, max_num_faces=1) as mesh:

        def score(scene: str) -> float | None:
            try:
                shot: str = obs.call(
                    "GetSourceScreenshot",
                    {"sourceName": scene, "imageFormat": "jpg", "imageWidth": CFG.SHOT_WIDTH, "imageCompressionQuality": 70},
                )["imageData"]
            except OBSSDKRequestError as error:
                if scene not in failing:
                    warn(f"no picture from {scene}, treating it as showing no face: {error}")
                    failing.add(scene)
                return None
            failing.discard(scene)
            encoded: bytes = base64.b64decode(shot.split(",", 1)[1])
            frame = cv2.imdecode(numpy.frombuffer(encoded, numpy.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise RuntimeError(f"OBS returned an undecodable frame for {scene}")
            found = mesh.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            if not found.multi_face_landmarks:
                return None
            points = found.multi_face_landmarks[0].landmark
            return frontalness(points[CFG.FACE_LEFT_EDGE].x, points[CFG.FACE_NOSE_TIP].x, points[CFG.FACE_RIGHT_EDGE].x)

        yield score


def _log(line: str) -> None:
    stamped: str = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}"
    print(stamped, flush=True)
    CFG.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with CFG.LOG_FILE.open("a") as log:
        log.write(stamped + "\n")


def _scene_for(cameras: list[str], camera: str) -> str:
    wanted: str = camera.lower()
    exact: list[str] = [s for s in cameras if s.lower() in (wanted, CFG.SCENE_PREFIX + wanted)]
    matches: list[str] = exact or [s for s in cameras if wanted in s.removeprefix(CFG.SCENE_PREFIX).lower()]
    if len(matches) != 1:
        raise SystemExit(f"[ERROR] '{camera}' matches {len(matches)} camera scenes: {cameras}")
    return matches[0]


# ----- commands ------------------------------------------------------------


def cmd_doctor(_: argparse.Namespace) -> int:
    obs = Obs()
    version: dict = obs.call("GetVersion")
    scenes: list[str] = obs.camera_scenes()
    virtual_camera_on: bool = obs.call("GetVirtualCamStatus")["outputActive"]
    print(f"[OK] OBS {version['obsVersion']} answering, {len(scenes)} camera scene(s): {scenes}")
    print(f"[{'OK' if virtual_camera_on else 'WARN'}] virtual camera {'on' if virtual_camera_on else 'off'}")
    if len(scenes) < 2:
        print("[ERROR] fewer than two camera scenes, there is nothing to switch between")
        return 1
    return 0


def _capture_devices(obs: Obs) -> list[dict]:
    """Ask OBS which cameras it can see, through a temporary input that is then removed."""
    probe_input: str = f"{CFG.PROBE_SCENE}-input"
    if CFG.PROBE_SCENE not in obs.scenes():
        obs.call("CreateScene", {"sceneName": CFG.PROBE_SCENE})
    try:
        obs.call("CreateInput", {"sceneName": CFG.PROBE_SCENE, "inputName": probe_input, "inputKind": CFG.CAPTURE_KIND})
        try:
            return obs.call("GetInputPropertiesListPropertyItems", {"inputName": probe_input, "propertyName": "device"})["propertyItems"]
        finally:
            obs.call("RemoveInput", {"inputName": probe_input})
    finally:
        obs.call("RemoveScene", {"sceneName": CFG.PROBE_SCENE})


def setup(obs: Obs) -> int:
    if CFG.CAPTURE_KIND not in obs.call("GetInputKindList", {"unversioned": True})["inputKinds"]:
        raise SystemExit(f"[ERROR] OBS has no '{CFG.CAPTURE_KIND}' input kind (this tool needs OBS on macOS)")
    devices: list[dict] = _capture_devices(obs)
    existing: list[str] = obs.camera_scenes()
    seen: dict[str, int] = {}
    for device in devices:
        name: str = device["itemName"]
        if not device["itemValue"] or name == CFG.OWN_OUTPUT_DEVICE:
            continue
        seen[name] = seen.get(name, 0) + 1
        label: str = name if seen[name] == 1 else f"{name} ({seen[name]})"
        scene: str = f"{CFG.SCENE_PREFIX}{label}"
        if scene in existing:
            print(f"[OK] exists   {scene}")
            continue
        obs.call("CreateScene", {"sceneName": scene})
        try:
            # OBS keeps scene and input names in one namespace, so the input is
            # named after the scene to avoid colliding with sources you already have.
            obs.call(
                "CreateInput",
                {
                    "sceneName": scene,
                    "inputName": f"{scene} input",
                    "inputKind": CFG.CAPTURE_KIND,
                    "inputSettings": {"device": device["itemValue"]},
                },
            )
        except Exception:
            obs.call("RemoveScene", {"sceneName": scene})  # or a rerun would report an empty scene as done
            raise
        obs.set_zoom(scene, 1.0)
        print(f"[OK] created  {scene}")
    if not obs.call("GetVirtualCamStatus")["outputActive"]:
        obs.call("StartVirtualCam")
        print("[OK] virtual camera start requested")
    return 0


def cmd_setup(_: argparse.Namespace) -> int:
    return setup(Obs())


def cmd_run(_: argparse.Namespace) -> int:
    obs = Obs()
    cameras: list[str] = obs.camera_scenes()
    if len(cameras) < 2:
        raise SystemExit(f"[ERROR] need at least two camera scenes to direct, found {cameras}. Run setup.")
    with face_scorer(obs, _log) as score:
        switcher = Switcher(obs, cameras, score, Overrides(CFG.STATE_DIR), _log, TIMING)
        _log(f"directing {cameras}, live={switcher.expected}")
        try:
            while True:
                tick_started: float = time.time()
                switcher.step(tick_started)
                time.sleep(max(0.0, 1.0 / CFG.POLL_HZ - (time.time() - tick_started)))
        except KeyboardInterrupt:
            _log("stopped")
    return 0


def cmd_scores(_: argparse.Namespace) -> int:
    obs = Obs()
    with face_scorer(obs, lambda line: print(f"[WARN] {line}", file=sys.stderr)) as score:
        scores: dict[str, float | None] = {camera: score(camera) for camera in obs.camera_scenes()}
    print(json.dumps(scores, indent=2))
    return 0


def cmd_force(args: argparse.Namespace) -> int:
    if not 0 < args.seconds < math.inf:  # also rejects nan
        raise SystemExit("[ERROR] --seconds must be a positive number")
    obs = Obs()
    scene: str = _scene_for(obs.camera_scenes(), args.camera)
    Overrides(CFG.STATE_DIR).write(scene, time.time(), args.seconds)
    obs.cut_to(scene)
    print(f"[OK] {scene} live for {args.seconds:.0f}s")
    return 0


def cmd_auto(_: argparse.Namespace) -> int:
    Overrides(CFG.STATE_DIR).request_auto()
    print("[OK] back to auto")
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    obs = Obs()
    status: dict = {
        "live": obs.live_scene(),
        "cameras": obs.camera_scenes(),
        "override": Overrides(CFG.STATE_DIR).read(time.time()),
    }
    print(json.dumps(status, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, handler, help_text in (
        ("doctor", cmd_doctor, "check that OBS answers and has camera scenes"),
        ("setup", cmd_setup, "make one scene per camera and start the virtual camera"),
        ("run", cmd_run, "keep the camera you are facing live, until Ctrl-C"),
        ("auto", cmd_auto, "end a manual hold"),
        ("status", cmd_status, "show the live scene, cameras and manual hold"),
        ("scores", cmd_scores, "score each camera once"),
    ):
        commands.add_parser(name, help=help_text).set_defaults(handler=handler)
    force = commands.add_parser("force", help="hold one camera live")
    force.add_argument("camera", help="scene name, or any unique part of the camera name")
    force.add_argument("--seconds", type=float, default=TIMING.manual_hold_s)
    force.set_defaults(handler=cmd_force)
    args: argparse.Namespace = parser.parse_args()
    try:
        return args.handler(args)
    except Exception as error:
        from obsws_python.error import OBSSDKRequestError

        if not isinstance(error, OBSSDKRequestError):
            raise
        raise SystemExit(f"[ERROR] OBS refused a request: {error}") from error


if __name__ == "__main__":
    sys.exit(main())

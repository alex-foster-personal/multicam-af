# multicam-af

multicam-af is an auto-director for OBS Studio on macOS: with two or more cameras around your desk, it makes the one you are facing go live in OBS's virtual camera. It is for people who take video calls with more than one camera and do not want to switch between them by hand.

Started Tue 13 Oct 2026 as a private tool. This public copy was cleaned up and published, with a fresh history, on Wed 23 Dec 2026.

![A small script feeds made-up face scores to the real switching rules: turn to the other camera and it cuts, glance away and it does not, pick a scene yourself and it waits.](docs/demo.svg)

**Status: not yet run against a real OBS.** The switching and setup logic is tested against a fake OBS. See [Known gaps](#known-gaps) before relying on it in a call.

## Requirements

- macOS. Only Apple silicon has been tried, and only with the fake OBS.
- A current [OBS Studio](https://obsproject.com/) with the `macos-avcapture` video capture source and the built-in WebSocket server. The server arrived in OBS 28, but the oldest release with that source has not been checked. `setup` stops with an error if the source is missing.
- [uv](https://docs.astral.sh/uv/). It fetches Python 3.11 and the Python packages on first run.
- At least two cameras.

## Install

```sh
git clone https://github.com/alex-foster-personal/multicam-af.git
cd multicam-af
```

Then in OBS:

1. Open Tools > WebSocket Server Settings, enable the server and press OK. The tool reads the port and password from OBS's own settings file, so there is nothing to copy.
2. Allow OBS to use the camera if macOS asks.

## Use

```sh
uv run director.py setup          # one scene per camera, named "cam: <camera>", and start the virtual camera
uv run director.py doctor         # is OBS answering, are there two or more camera scenes, is the virtual camera on
uv run director.py scores         # one score per camera: 1.0 is face-on, null is no face seen
uv run director.py run            # direct until Ctrl-C
```

In Zoom, Meet or another call app, select **OBS Virtual Camera** once. If it is not listed, start the virtual camera in OBS and approve it in macOS if asked. The virtual camera carries no sound, so pick your microphone in the call app as usual.

While `run` is going, from a second terminal:

```sh
uv run director.py force "facetime"       # any unique part of a camera name, held for 20 seconds
uv run director.py force "facetime" --seconds 300
uv run director.py auto                   # end the hold now
uv run director.py status                 # live scene, camera scenes, current hold
```

You can also just switch scenes in OBS, by clicking or with a hotkey (Settings > Hotkeys).

## How it works

About five times a second at most, `run` asks OBS for a small screenshot of each camera scene, finds one face in it with MediaPipe Face Mesh, and scores how centred the nose is between the two sides of the face. Then:

- The highest score goes live, if it beats the live camera by at least 0.15 and the last cut was at least 1.2 seconds ago. If the live camera sees no face and another does, that one takes over, after the same 1.2 seconds.
- If no camera sees a face, nothing changes.
- **Starting from a regular scene:** if OBS is on a scene that is not a `cam:` scene when you start `run`, it cuts to a camera as soon as one sees a face. Starting `run` is the go-ahead to put you on camera.
- **Manual cuts win.** A scene you pick yourself is held for 20 seconds, and a camera scene slowly pushes in (up to 12%) while held. After the hold, a camera scene goes back to automatic switching. A regular scene (slides, "be right back") stays until you switch to a camera scene or run `auto`.

The code is three files: `rules.py` (the scoring and cut rules), `switcher.py` (the loop's state) and `director.py` (OBS, faces and the command line). The timing values are in `Timing` in `switcher.py`.

The tool's own code talks only to OBS on `127.0.0.1`. Screenshots are processed in memory and not saved. A log of cuts and their scores goes to `~/Library/Logs/io.github.alex-foster-personal.multicam-af.log`, and holds are passed between commands in `~/.local/state/multicam-af/`.

## Test

```sh
uv run --no-project --with pytest==8.4.2 pytest -q
```

The tests need no OBS and no camera.

## Uninstall

Nothing is installed as a service or app. To remove what the tool made:

1. In OBS, stop the virtual camera and delete the `cam:` scenes.
2. Delete the cloned folder, `~/.local/state/multicam-af/` and `~/Library/Logs/io.github.alex-foster-personal.multicam-af.log`.

Downloaded Python packages stay in uv's shared cache until you clean it.

## Known gaps

- **No live OBS verification.** Camera setup, screenshots of scenes that are not live, cuts, push-in and the virtual camera have not been run against a real OBS. The command line has been run against a stand-in that speaks the OBS WebSocket protocol.
- Face scoring has not been tried on real faces in this copy, and the margin and hold times may need tuning for your camera placement.
- The score only measures left-to-right head turn. A camera above or below you is not told apart by tilt.
- With more than one person in view, only one face is scored.
- `run` reads the list of camera scenes once. Restart it after adding or removing a camera.
- The push-in and `run` resize every source in a `cam:` scene to fill the canvas, including overlays you add there. Regular scenes are never resized.
- Selecting the scene that is already live does not count as a manual cut.
- Run only one `run` at a time.
- On Apple silicon, uv may print `Uninstalled 1 package` and `Installed 1 package` on every `uv run director.py`. The `mediapipe` 0.10.21 wheel is labelled for Intel inside although its binaries cover both, so uv installs it again each time.
- Intel Macs are untested.

## Licence

Apache-2.0. See [LICENSE](LICENSE). Copyright 2026 Alex Foster.

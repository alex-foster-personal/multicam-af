# Notes for coding agents

- `rules.py` is pure. `switcher.py` holds the loop state and reaches OBS only through the object it is given. `director.py` has the OBS client, face scoring and command line.
- Test: `uv run --no-project --with pytest==8.4.2 pytest -q`.
- Keep `cv2`, `mediapipe`, `numpy` and `obsws_python` imports inside functions in `director.py`, so tests run without them.
- Never resize or edit a scene that does not start with `cam: ` (the temporary probe scene that `setup` creates and removes is the one exception). `run` must never switch away from a regular scene the user chose by hand, unless they then run `auto` or `force`.
- `run`, `setup` and `force` change what a real call sees. Do not run them against someone's OBS without being asked.
- After changing dependencies: `uv lock --script director.py`.

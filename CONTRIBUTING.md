# Contributing

Issues and pull requests are welcome, especially reports from running against a real OBS: say which OBS and macOS versions, which cameras, and what happened.

- Run `uv run --no-project --with pytest==8.4.2 pytest -q` before opening a pull request.
- Add a test for any change to `rules.py` or `switcher.py`.
- If you change dependencies in `director.py`, run `uv lock --script director.py` and commit the lock file.
- Do not attach screenshots or recordings that show people.

Contributions are accepted under the Apache-2.0 licence.

# Contributing

```sh
git clone https://github.com/aicoder2009/imago && cd imago
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

The same checks run on every pull request.

## How the code is laid out

| File | What it does |
| --- | --- |
| `model.py` | Describes a document |
| `ops.py` | Edits the description; every operation is here |
| `render.py` | Turns the description into pixels |
| `raw.py` | Reads camera files |
| `develop.py` | The develop settings |
| `store.py` | Projects on disk, undo and redo |
| `cli.py` | The commands |
| `server.py` | The MCP server |
| `skill/` | What agents read |

A project is a folder. `states/` holds one JSON file per step, `assets/` holds pixels named by their hash, and `project.json` points at the current step.

## The website and this wiki

The website is in `site/`, plain HTML, CSS and JavaScript without a build step. A push to `main` deploys it.

These wiki pages are in `docs/wiki/`, and a push to `main` copies them here. Edit them there. [[Commands]] and [[Operations]] are printed by the program; after changing a command or an operation, run `uv run python docs/reference.py`.

## Releasing

1. Raise the version in `pyproject.toml` and `src/imago/__init__.py`.
2. Run `uv build --wheel -o dist` and replace the wheel in `site/`.
3. Update its file name in `README.md`, `docs/wiki/` and `site/install.html`.

## License

The code is under the [MIT license](https://github.com/aicoder2009/imago/blob/main/LICENSE). By contributing you agree that your work is released under it. The landscape photos in `site/img/` belong to their photographer and are not covered.

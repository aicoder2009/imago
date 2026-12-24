"""Command line: run the server, or make the same edits from a shell."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .api import Imago
from .errors import ImagoError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="imago", description="A layered image editor for AI agents.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument(
        "--root", action="append", type=Path, metavar="DIR",
        help="folder Imago may read and write; repeatable; default is the current folder",
    )  # fmt: skip
    sub = p.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the MCP server")
    serve.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    serve.add_argument("--port", type=int, default=8765)

    new = sub.add_parser("create", help="start a project")
    new.add_argument("project")
    new.add_argument("--image")
    new.add_argument("--width", type=int)
    new.add_argument("--height", type=int)
    new.add_argument("--background")

    folder = sub.add_parser("browse", help="list the photos in a folder")
    folder.add_argument("folder", nargs="?", default=".")
    folder.add_argument("--sheet", help="also save a contact sheet here")
    folder.add_argument("--offset", type=int, default=0)

    many = sub.add_parser("batch", help="give many photos the same edits")
    many.add_argument("images", nargs="+")
    many.add_argument("--output", required=True, help="folder for the results")
    many.add_argument("--look-from", help="project whose develop settings to copy")
    many.add_argument("--ops", help="JSON file with ops")
    many.add_argument("--format", default="jpg", choices=["jpg", "png", "webp", "tif"])
    many.add_argument("--quality", type=int, default=92)
    many.add_argument("--width", type=int)
    many.add_argument("--height", type=int)
    many.add_argument("--overwrite", action="store_true")

    show = sub.add_parser("inspect", help="list layers and the selection")
    show.add_argument("project")

    edit = sub.add_parser("edit", help="apply a JSON list of ops")
    edit.add_argument("project")
    edit.add_argument("ops", help="JSON file, or - for standard input")
    edit.add_argument("--dry-run", action="store_true")

    look = sub.add_parser("view", help="save a preview picture")
    look.add_argument("project")
    look.add_argument("output")
    look.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    look.add_argument("--max-size", type=int, default=1024)
    look.add_argument("--grid", action="store_true")
    look.add_argument("--selection", action="store_true")
    look.add_argument("--compare-to")

    past = sub.add_parser("history", help="list, undo, redo, go_to or checkpoint")
    past.add_argument("project")
    past.add_argument("action", nargs="?", default="list", choices=["list", "undo", "redo", "go_to", "checkpoint"])
    past.add_argument("to", nargs="?")

    out = sub.add_parser("export", help="write the flattened image")
    out.add_argument("project")
    out.add_argument("output")
    out.add_argument("--quality", type=int, default=92)
    out.add_argument("--width", type=int)
    out.add_argument("--height", type=int)
    out.add_argument("--overwrite", action="store_true")
    out.add_argument("--bits", type=int, default=8, choices=[8, 16])

    sub.add_parser("schema", help="print the JSON schema of every op")
    sub.add_parser("fonts", help="list installed fonts")
    return p


def _read_ops(source: str) -> list:
    try:
        return json.loads(sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ImagoError(f"cannot read ops: {e}") from None


def _run(a: argparse.Namespace) -> object:
    roots = a.root or [Path.cwd()]
    if a.command == "serve":
        from .server import build_server

        server = build_server(roots)
        server.run("streamable-http", port=a.port) if a.http else server.run("stdio")
        return None
    app = Imago(roots)
    match a.command:
        case "create":
            return app.create(a.project, a.image, a.width, a.height, a.background)
        case "inspect":
            return app.inspect(a.project)
        case "edit":
            return app.edit(a.project, _read_ops(a.ops), a.dry_run)[0]
        case "browse":
            info, sheet = app.browse(a.folder, a.offset)
            if a.sheet and sheet:
                sheet.save(app.workspace.resolve(a.sheet))
            return info
        case "batch":
            ops = _read_ops(a.ops) if a.ops else None
            size = a.width, a.height
            return app.batch(a.images, a.output, ops, a.look_from, a.format, a.quality, *size, a.overwrite)[0]
        case "view":
            target = app.workspace.resolve(a.output)
            info, picture = app.look(
                a.project, a.region, a.max_size, a.grid, show_selection=a.selection, compare_to=a.compare_to
            )
            picture.save(target)
            return info | {"path": str(target)}
        case "history":
            return app.history(a.project, a.action, a.to)
        case "export":
            return app.export(a.project, a.output, a.quality, a.width, a.height, overwrite=a.overwrite, bits=a.bits)
        case "schema":
            from .ops import OPS

            return OPS.json_schema()
        case "fonts":
            from .text import installed_fonts

            return sorted(f[0] for f in installed_fonts().values())
    return None


def main() -> int:
    try:
        result = _run(_parser().parse_args())
    except (ImagoError, ValueError) as e:
        print(f"imago: {e}", file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0

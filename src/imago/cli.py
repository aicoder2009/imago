"""The command line. Everything Imago does is here; `imago serve` offers the same over MCP."""

from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import sys
import webbrowser
from pathlib import Path

from PIL import Image

from . import __version__, reference, review, view
from .api import Imago
from .errors import ImagoError
from .ops import OPS
from .text import installed_fonts

SHEET = 24


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="imago", description="Lightroom and Photoshop for AI agents.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument(
        "--root", action="append", type=Path, metavar="DIR",
        help="limit reading and writing to this folder; repeatable; serve defaults to the current folder",
    )  # fmt: skip
    sub = p.add_subparsers(dest="command", required=True)

    folder = sub.add_parser("browse", help="list the photos in a folder, with camera facts")
    folder.add_argument("folder", nargs="?", default=".")
    folder.add_argument("--sheet", help="also save a contact sheet of the listed photos here")
    folder.add_argument("--offset", type=int, default=0)
    folder.add_argument("--limit", type=int, default=24)

    new = sub.add_parser(
        "create", help="start a project from a RAW, JPEG, HEIC, PNG, WebP, TIFF or layered PSD file, or empty"
    )
    new.add_argument("project", help="folder to create, such as sunset.imago")
    new.add_argument("--image", help="the photo to open; it is copied, never changed")
    new.add_argument("--width", type=int, help="canvas width when there is no image")
    new.add_argument("--height", type=int, help="canvas height when there is no image")
    new.add_argument("--background", help="color of an empty canvas; default is transparent")
    _preview_option(new)

    edit = sub.add_parser("edit", help="apply a JSON list of ops as one undo step")
    edit.add_argument("project")
    edit.add_argument("ops", help="the JSON itself, a JSON file, or - for standard input")
    edit.add_argument("--dry-run", action="store_true", help="report and preview without saving")
    _preview_option(edit)

    look = sub.add_parser("view", help="save a picture of the canvas to look at")
    look.add_argument("project")
    look.add_argument("output", nargs="?", help="default is view.jpg inside the project")
    look.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"), help="zoom in, in canvas pixels")
    look.add_argument("--max-size", type=int, default=1024)
    look.add_argument("--grid", action="store_true", help="overlay canvas coordinates")
    look.add_argument("--selection", action="store_true", help="show what is selected")
    look.add_argument("--layers", nargs="+", metavar="LAYER", help="show only these layers")
    look.add_argument("--compare-to", metavar="STEP", help="step number or checkpoint to show next to now")
    look.add_argument("--difference", action="store_true", help="with --compare-to, highlight what changed")

    gauge = sub.add_parser("measure", help="read brightness, clipping, colors and text contrast")
    gauge.add_argument("project")
    gauge.add_argument("--point", type=int, nargs=2, action="append", metavar=("X", "Y"), help="repeatable")
    gauge.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    gauge.add_argument("--text", nargs="+", metavar="LAYER", help="text layers to check for contrast")

    looks = sub.add_parser("luts", help="see a photo under several LUTs at once, to pick one")
    looks.add_argument("project")
    looks.add_argument("luts", nargs="+", help=".cube files or Hald PNGs, or quoted patterns such as 'luts/*.cube'")

    show = sub.add_parser("inspect", help="list layers, their settings, and the selection")
    show.add_argument("project")

    past = sub.add_parser("history", help="list, undo, redo, go_to or checkpoint")
    past.add_argument("project")
    past.add_argument("action", nargs="?", default="list", choices=["list", "undo", "redo", "go_to", "checkpoint"])
    past.add_argument("to", nargs="?", help="step number or checkpoint name")

    out = sub.add_parser("export", help="write the finished image")
    out.add_argument("project")
    out.add_argument("output", help="a .jpg, .png, .webp, .tif or .psd file")
    _size_options(out)
    out.add_argument("--bits", type=int, default=8, choices=[8, 16], help="16 is for PNG and TIFF")
    out.add_argument("--enhance", action="store_true", help="when enlarging, keep edges crisp with a neural network")
    out.add_argument("--layers", nargs="+", metavar="LAYER", help="export only these layers")
    out.add_argument("--background", default="#ffffff", help="color behind transparency in a JPEG")

    many = sub.add_parser("batch", help="give many photos the same edits and export them")
    many.add_argument("images", nargs="+", help="files, or quoted patterns such as 'shoot/*.CR2'")
    many.add_argument("--output", required=True, help="folder for the results")
    many.add_argument("--look-from", metavar="PROJECT", help="copy the develop settings of this project's photo")
    many.add_argument("--ops", help="ops for every photo: the JSON itself, a JSON file, or -")
    many.add_argument("--format", default="jpg", choices=["jpg", "png", "webp", "tif"])
    many.add_argument("--sheet", help="also save contact sheets of the results here, 24 photos on each")
    many.add_argument("--skip-existing", action="store_true", help="continue a batch that was interrupted")
    _size_options(many)

    sort = sub.add_parser("cull", help="find the soft, badly exposed and repeated photos in a shoot")
    sort.add_argument("images", nargs="+", help="files, or quoted patterns such as 'shoot/*.CR2'")
    sort.add_argument("--sheet", help="also save contact sheets here, labeled keep or check")

    join = sub.add_parser("merge", help="make one picture from several: hdr, panorama or focus stack")
    join.add_argument("kind", choices=["hdr", "panorama", "focus"])
    join.add_argument("images", nargs="+", help="files or quoted patterns, in any order")
    join.add_argument("--output", required=True, help="such as merged.tif; open it with create to edit on")
    join.add_argument("--overwrite", action="store_true")

    check = sub.add_parser("review", help="a page on this computer to approve or turn down edits")
    check.add_argument("edited", help="folder of finished photos")
    check.add_argument("--originals", help="folder of the photos they came from, to show before and after")
    check.add_argument("--port", type=int, default=8790)
    check.add_argument("--no-open", action="store_true", help="do not open a browser")
    check.add_argument("--results", action="store_true", help="print the verdicts so far and stop")

    ref = sub.add_parser("ops", help="list the edit ops, or the parameters of the ones you name")
    ref.add_argument("names", nargs="*")
    sub.add_parser("fonts", help="list installed fonts")
    sub.add_parser("schema", help="print the JSON schema of every op")

    skill = sub.add_parser("install-skill", help="teach AI agents on this computer to use Imago")
    skill.add_argument("--project", action="store_true", help="install into the current folder, not your home folder")
    skill.add_argument("--dir", type=Path, action="append", help="a skills folder to use instead; repeatable")

    serve = sub.add_parser("serve", help="run as an MCP server, for agents without a shell")
    serve.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    serve.add_argument("--port", type=int, default=8765)
    return p


def _preview_option(p: argparse.ArgumentParser) -> None:
    p.add_argument("--no-preview", action="store_true", help="do not write preview.jpg")


def _size_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--quality", type=int, default=92, help="1 to 100, for JPEG and WebP")
    p.add_argument("--width", type=int, help="one side alone keeps the proportions")
    p.add_argument("--height", type=int)
    p.add_argument("--overwrite", action="store_true", help="replace an existing file")


def _read_ops(source: str) -> list:
    try:
        if source.lstrip().startswith(("[", "{")):
            text = source
        else:
            text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
        ops = json.loads(text)
    except (OSError, ValueError) as e:
        raise ImagoError(f"cannot read ops: {e}") from None
    return [ops] if isinstance(ops, dict) else ops


def _save_jpeg(picture: Image.Image, target: Path) -> str:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        picture.convert("RGB").save(target, quality=90, subsampling=0)
    except (OSError, ValueError) as e:
        raise ImagoError(f"cannot save '{target}': {e}") from None
    return str(target)


def _preview(app: Imago, project: str, info: dict, picture: Image.Image | None = None) -> dict:
    """Leave a picture of the result inside the project, for the agent to open."""
    picture = view.on_checkerboard(view.fit_to(picture or app.project(project).render(), 1024))
    return {"preview": _save_jpeg(picture, app.workspace.resolve(project) / "preview.jpg"), **info}


def _batch(app: Imago, a: argparse.Namespace) -> dict:
    info, thumbs = app.batch_all(
        a.images, a.output, _read_ops(a.ops) if a.ops else None, a.look_from, a.format, a.quality, a.width, a.height,
        a.overwrite, a.skip_existing, progress=_progress,
    )  # fmt: skip
    if a.sheet and thumbs:
        info["sheets"] = _sheets(app, a.sheet, thumbs)
    return info


def _sheets(app: Imago, path: str, thumbs: list) -> list[str]:
    target = app.workspace.resolve(path)
    pages = [thumbs[i : i + SHEET] for i in range(0, len(thumbs), SHEET)]
    names = [target if len(pages) == 1 else target.with_stem(f"{target.stem}-{n + 1}") for n in range(len(pages))]
    return [_save_jpeg(view.contact_sheet(p), n) for p, n in zip(pages, names, strict=True)]


def _progress(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def install_skill(folders: list[Path]) -> list[str]:
    source = Path(__file__).parent / "skill"
    done = []
    for folder in folders:
        target = folder.expanduser().resolve() / "imago"
        try:
            shutil.copytree(source, target, dirs_exist_ok=True)
        except OSError as e:
            raise ImagoError(f"cannot install to '{target}': {e}") from None
        done.append(str(target / "SKILL.md"))
    return done


def _format(result: object) -> str:
    """JSON with one line per field or list item, so that it is short and still easy to scan."""

    def flat(x: object) -> str:
        return json.dumps(x, ensure_ascii=False)

    def items(x: list) -> str:
        return "[\n    " + ",\n    ".join(map(flat, x)) + "\n  ]" if x and isinstance(x[0], dict) else flat(x)

    if not isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False, indent=1)
    lines = [f"  {flat(k)}: {items(v) if isinstance(v, list) else flat(v)}" for k, v in result.items()]
    return "{\n" + ",\n".join(lines) + "\n}"


def _serve(a: argparse.Namespace) -> None:
    try:
        from .server import build_server
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "mcp":
            raise
        raise ImagoError("the MCP server is an extra; install imago-editor[mcp]") from None
    server = build_server(a.root or [Path.cwd()])
    server.run("streamable-http", port=a.port) if a.http else server.run("stdio")


def _run(a: argparse.Namespace) -> object:
    """The result to print: text as it is, anything else as JSON."""
    # Whoever runs this has a shell already, so a limit here is a choice. Over MCP it is the default.
    app = Imago(a.root or [Path.cwd(), Path(Path.cwd().anchor)])
    match a.command:
        case "serve":
            return _serve(a)
        case "review":
            resolve = app.workspace.resolve
            session = review.Review(resolve(a.edited), resolve(a.originals) if a.originals else None)
            if a.results:
                return session.summary()
            with review.server(session, a.port) as page:
                address = f"http://127.0.0.1:{page.server_port}/"
                _progress(f"Review at {address} and press Ctrl+C when done")
                if not a.no_open:
                    webbrowser.open(address)
                with contextlib.suppress(KeyboardInterrupt):
                    page.serve_forever()
            return session.summary()
        case "browse":
            info, sheet = app.browse(a.folder, a.offset, a.limit)
            if a.sheet and sheet:
                info = {"sheet": _save_jpeg(sheet, app.workspace.resolve(a.sheet)), **info}
            return info
        case "create":
            info = app.create(a.project, a.image, a.width, a.height, a.background)
            return info if a.no_preview else _preview(app, a.project, info)
        case "edit":
            info, picture = app.edit(a.project, _read_ops(a.ops), a.dry_run)
            return info if a.no_preview else _preview(app, a.project, info, picture)
        case "view":
            how = "difference" if a.difference else "side_by_side"
            info, picture = app.look(a.project, a.region, a.max_size, a.grid, a.layers, a.selection, a.compare_to, how)
            target = app.workspace.resolve(a.output or f"{a.project}/view.jpg")
            return {"picture": _save_jpeg(picture, target), **info}
        case "measure":
            return app.measure(a.project, a.point, a.region, a.text)
        case "luts":
            info, sheet = app.try_luts(a.project, a.luts)
            return {"sheet": _save_jpeg(sheet, app.workspace.resolve(a.project) / "luts.jpg"), **info}
        case "inspect":
            return app.inspect(a.project)
        case "history":
            info = app.history(a.project, a.action, a.to)
            return _preview(app, a.project, info) if a.action in ("undo", "redo", "go_to") else info
        case "export":
            return app.export(
                a.project,
                a.output,
                a.quality,
                a.width,
                a.height,
                a.layers,
                a.background,
                a.overwrite,
                a.bits,
                a.enhance,
            )
        case "batch":
            return _batch(app, a)
        case "cull":
            info, thumbs = app.cull(a.images, _progress)
            if a.sheet and thumbs:
                info["sheets"] = _sheets(app, a.sheet, thumbs)
            return info
        case "merge":
            info, picture = app.merge(a.kind, a.images, a.output, a.overwrite)
            preview = app.workspace.resolve(a.output).with_suffix(".preview.jpg")
            return {"preview": _save_jpeg(picture, preview), **info}
        case "ops":
            return reference.details(a.names) if a.names else reference.overview()
        case "schema":
            return json.dumps(OPS.json_schema(), indent=2)
        case "fonts":
            return "\n".join(sorted(f[0] for f in installed_fonts().values()))
        case "install-skill":
            home = Path.cwd() if a.project else Path.home()
            return {"installed": install_skill(a.dir or [home / ".claude/skills", home / ".agents/skills"])}
    return None


def main() -> int:
    try:
        result = _run(_parser().parse_args())
    except (ImagoError, ValueError) as e:
        print(f"imago: {e}", file=sys.stderr)
        return 1
    if result is not None:
        print(result if isinstance(result, str) else _format(result))
    return 0

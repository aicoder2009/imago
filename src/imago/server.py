"""The MCP server: nine tools over stdio or HTTP."""

from __future__ import annotations

import functools
import io
import json
import threading
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from PIL import Image as PILImage
from pydantic import Field

from . import __version__
from .api import Imago
from .errors import ImagoError
from .ops import Op
from .view import fit_to, on_checkerboard

INSTRUCTIONS = """\
Imago edits photos the way Lightroom does and composes images the way Photoshop does, through tools.

Workflow: browse a folder, create a project from a photo (RAW, JPEG, PNG, ...), view it, edit it with batches of
ops, check the preview, then export.
To improve a photo, use the develop op: it works from the RAW data, and settings can be changed again at any time.
Start with auto=true or judge from view and measure, set white balance, then tone, then color, then detail.
For part of a photo, select it and use develop_local. Use layers and add_adjustment for compositing and design.
To give many photos one look, finish one of them, then call batch with look_from.
All coordinates are canvas pixels from the top left, never pixels of a downscaled view. Before placing or
selecting something precisely, call view with grid=true, and zoom in with region.
Edits never destroy pixels: everything is a layer, mask or filter, and history can undo any step.
A selection stays active until deselect. While active it limits add_fill, add_adjustment and add_filter.
Check a selection with view show_selection=true before relying on it.
Refer to layers by id or by the name you gave them. A batch applies fully or not at all.
"""

ProjectPath = Annotated[str, Field(description="project folder, e.g. poster.imago")]
RegionArg = Annotated[list[int] | None, Field(description="[x, y, width, height] in canvas px")]


def _content(info: dict, picture: PILImage.Image | None = None) -> list:
    out: list = [json.dumps(info, ensure_ascii=False)]
    if picture is not None:
        data = io.BytesIO()
        picture.save(data, "JPEG", quality=90, subsampling=0)
        out.append(Image(data=data.getvalue(), format="jpeg"))
    return out


def build_server(roots: list[Path]) -> MCPServer:
    app = Imago(roots)
    server = MCPServer("imago", instructions=INSTRUCTIONS, version=__version__)
    lock = threading.Lock()

    def tool(**hints):
        """Register a tool that runs one at a time and reports problems the agent can fix."""

        def wrap(fn):
            @functools.wraps(fn)
            def guarded(*args, **kwargs):
                with lock:
                    try:
                        return fn(*args, **kwargs)
                    except ImagoError as e:
                        raise ToolError(str(e)) from None

            notes = ToolAnnotations(open_world_hint=False, **hints)
            return server.tool(annotations=notes, structured_output=False)(guarded)

        return wrap

    @tool(read_only_hint=True)
    def browse(
        folder: str = ".",
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=48)] = 24,
    ) -> list:
        """See the photos in a folder: a contact sheet, plus camera, lens, exposure and size of each."""
        return _content(*app.browse(folder, offset, limit))

    @tool(destructive_hint=True)
    def batch(
        images: Annotated[list[str], Field(min_length=1, description="files or patterns such as shoot/*.CR3")],
        output: Annotated[str, Field(description="folder for the exported pictures")],
        look_from: Annotated[str | None, Field(description="project whose develop settings to copy")] = None,
        ops: Annotated[list[dict] | None, Field(description="same ops as edit, run after look_from")] = None,
        format: Literal["jpg", "png", "webp", "tif"] = "jpg",
        quality: Annotated[int, Field(ge=1, le=100)] = 92,
        width: Annotated[int | None, Field(gt=0, description="scale to fit; proportions are kept")] = None,
        height: Annotated[int | None, Field(gt=0)] = None,
        overwrite: bool = False,
    ) -> list:
        """Give up to 40 photos the same edits and export them. Returns a contact sheet of the results.
        Local adjustments are not copied, because they belong to one picture."""
        return _content(*app.batch(images, output, ops, look_from, format, quality, width, height, overwrite))

    @tool(destructive_hint=False)
    def create(
        project: ProjectPath,
        image: Annotated[
            str | None, Field(description="photo to open, RAW included; the file is never modified")
        ] = None,
        width: int | None = None,
        height: int | None = None,
        background: Annotated[str | None, Field(description="color; omit for transparent")] = None,
    ) -> list:
        """Start a project from an image file, or as an empty canvas with a width and height."""
        info = app.create(project, image, width, height, background)
        return _content(info, app.look(project)[1])

    @tool(read_only_hint=True)
    def inspect(project: ProjectPath) -> list:
        """List the canvas size, every layer with its settings and bounds, and the active selection."""
        return _content(app.inspect(project))

    @tool(read_only_hint=True)
    def view(
        project: ProjectPath,
        region: RegionArg = None,
        max_size: Annotated[int, Field(ge=64, le=2048, description="longest side of the returned picture")] = 1024,
        grid: Annotated[bool, Field(description="overlay lines labeled with canvas coordinates")] = False,
        layers: Annotated[list[str] | None, Field(description="show only these layers")] = None,
        show_selection: bool = False,
        compare_to: Annotated[str | int | None, Field(description="step number or checkpoint name")] = None,
        compare: Literal["side_by_side", "difference"] = "side_by_side",
    ) -> list:
        """See the canvas: all of it, a zoomed region, single layers, the selection, or then versus now."""
        return _content(*app.look(project, region, max_size, grid, layers, show_selection, compare_to, compare))

    @tool(read_only_hint=True)
    def measure(
        project: ProjectPath,
        points: Annotated[list[list[int]] | None, Field(description="[x, y] pairs to read colors at")] = None,
        region: RegionArg = None,
        text_layers: Annotated[list[str] | None, Field(description="check these for legible contrast")] = None,
    ) -> list:
        """Get exact numbers: colors at points, brightness and clipping of a region, contrast of text."""
        return _content(app.measure(project, points, region, text_layers))

    @tool(destructive_hint=False)
    def edit(
        project: ProjectPath,
        ops: Annotated[list[Op], Field(min_length=1, max_length=200)],
        preview: Annotated[int, Field(ge=0, le=2048, description="longest side of the picture; 0 for none")] = 768,
        dry_run: Annotated[bool, Field(description="show the result without saving it")] = False,
    ) -> list:
        """Apply a batch of ops in order, as one undo step. Returns what changed, warnings and a preview."""
        info, after = app.edit(project, ops, dry_run)
        return _content(info, on_checkerboard(fit_to(after, preview)) if preview else None)

    @tool(destructive_hint=False)
    def history(
        project: ProjectPath,
        action: Literal["list", "undo", "redo", "go_to", "checkpoint"] = "list",
        to: Annotated[str | int | None, Field(description="go_to: step or checkpoint; checkpoint: its name")] = None,
    ) -> list:
        """List steps, undo, redo, jump to a step, or name the current one so you can return to it.
        Editing after going back discards the steps that were ahead."""
        return _content(app.history(project, action, to))

    @tool(destructive_hint=True)
    def export(
        project: ProjectPath,
        path: Annotated[str, Field(description="ends in .png, .jpg, .webp, .tif or .psd")],
        quality: Annotated[int, Field(ge=1, le=100)] = 92,
        width: Annotated[int | None, Field(gt=0, description="scale to fit; proportions are kept")] = None,
        height: Annotated[int | None, Field(gt=0)] = None,
        layers: Annotated[list[str] | None, Field(description="export only these layers")] = None,
        background: Annotated[str, Field(description="fills transparency in JPEG")] = "#ffffff",
        overwrite: bool = False,
        bits: Annotated[Literal[8, 16], Field(description="16 needs .tif or .png and a single photo layer")] = 8,
    ) -> list:
        """Write the flattened image to a file."""
        return _content(app.export(project, path, quality, width, height, layers, background, overwrite, bits))

    return server

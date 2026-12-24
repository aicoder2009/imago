"""What agents can do, independent of how they connect. The MCP server and the CLI both call this."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageCms
from pydantic import ValidationError

from . import model as m
from . import view
from .errors import ImagoError
from .ops import Editor, explain, parse_ops, run_ops
from .render import layer_bounds
from .store import Project, Workspace, read_image

FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF"}


class Imago:
    def __init__(self, roots: list[Path]):
        self.workspace = Workspace(roots)
        self._open: dict[Path, Project] = {}

    def project(self, path: str) -> Project:
        full = self.workspace.resolve(path)
        if full not in self._open:
            if len(self._open) >= 4:
                self._open.pop(next(iter(self._open)))
            self._open[full] = Project(full)
        else:
            self._open[full].reload()
        return self._open[full]

    def create(
        self, project: str, image: str | None, width: int | None, height: int | None, background: str | None
    ) -> dict:
        path = self.workspace.resolve(project)
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ImagoError(f"'{project}' already exists; use it as it is, or pick another name")
        if bool(image) == bool(width and height):
            raise ImagoError("give either an image to open, or a width and height for an empty canvas")
        try:
            if image:
                if background:
                    raise ImagoError("background is for empty canvases; use add_fill and reorder instead")
                source = self.workspace.resolve(image)
                pixels = read_image(source)
                state = m.State(width=pixels.width, height=pixels.height)
            else:
                pixels = None
                state = m.State(width=width, height=height)
                if background:
                    fill = m.Fill(color=background)
                    state.layers.append(m.Layer(id="L1", name="background", content=fill))
                    state.next_id = 2
        except ValidationError as e:
            raise ImagoError(explain(e)) from None
        self._open.pop(path, None)
        created = Project.create(
            path, state, f"open {source.name}" if image else f"new {width}x{height} canvas", pixels
        )
        self._open[path] = created
        return {"project": str(path), **view.describe(created)}

    def inspect(self, project: str) -> dict:
        return view.describe(self.project(project))

    def edit(self, project: str, ops: list[Any], dry_run: bool = False) -> tuple[dict, Image.Image]:
        """Apply a batch. Returns a report and the new composite."""
        if not ops:
            raise ImagoError("ops is empty")
        p = self.project(project)
        parsed = parse_ops(ops)
        editor = Editor(p, self.workspace)
        old_state = p.state
        before = p.render(old_state)
        run_ops(editor, parsed)
        state = editor.state
        after = p.render(state)
        report: dict = {"step": p.current["step"]}
        if dry_run:
            report["dry_run"] = "nothing was saved"
        elif state != old_state:
            report["step"] = p.commit(state, _label(parsed))
        report |= view.difference(before, after)
        old = {x.id: x for x in old_state.layers}
        touched = [x for x in state.layers if x != old.get(x.id)]
        if touched:
            report["layers_added_or_changed"] = [view.describe_layer(x, p.asset) for x in reversed(touched)]
        if gone := [i for i in old if i not in {x.id for x in state.layers}]:
            report["layers_removed"] = gone
        report["selection"] = view.describe_selection(p, state)
        notes = [*editor.notes, *_warnings(state, touched, p.asset)]
        invisible = report.get("changed_percent") == 0 and any(
            not o.op.startswith(("select_", "modify_")) for o in parsed
        )
        if invisible and state.model_dump(exclude={"selection"}) != old_state.model_dump(exclude={"selection"}):
            notes.append("no visible pixel changed; the layer may be hidden, covered or masked")
        if notes:
            report["warnings"] = notes
        return report, after

    def look(
        self,
        project: str,
        region: list[int] | None = None,
        max_size: int = 1024,
        grid: bool = False,
        layers: list[str] | None = None,
        show_selection: bool = False,
        compare_to: str | int | None = None,
        compare: Literal["side_by_side", "difference"] = "side_by_side",
    ) -> tuple[dict, Image.Image]:
        p = self.project(project)
        state = p.state
        if layers:
            state = Editor(p, self.workspace).isolated(layers)
        full = p.render(state)
        box = view.clip_region(region, *full.size)
        info: dict = {"canvas": list(full.size), "region": [box[0], box[1], box[2] - box[0], box[3] - box[1]]}
        max_size = min(max(max_size, 64), 2048)
        if compare_to is not None:
            step = p.steps[p.find_step(compare_to)]["step"]
            old = p.render(p.state_at(step))
            info["compared_to_step"] = step
            if compare == "difference":
                info |= view.difference(old, full)
                picture = view.fit_to(view.heatmap(old, full).crop(box), max_size)
                info["showing"] = "changed pixels in orange over a dimmed copy"
            else:
                same = old.size == full.size
                left = old.crop(box) if same else old
                joined = view.side_by_side(view.fit_to(left, max_size), view.fit_to(full.crop(box), max_size))
                picture = view.fit_to(joined, max_size)
                info["showing"] = "left: then, right: now"
            return info, picture
        if show_selection:
            mask = p.asset(state.selection) if state.selection else None
            if mask is None:
                raise ImagoError("there is no active selection")
            info["showing"] = "selected area in normal color with a cyan edge; everything else tinted red"
            picture = view.fit_to(view.tint_selection(full, mask).crop(box), max_size, zoom=True)
        else:
            picture = view.on_checkerboard(view.fit_to(full.crop(box), max_size, zoom=True))
        info["canvas_px_per_image_px"] = round((box[2] - box[0]) / picture.width, 4)
        if grid:
            info["grid_spacing_canvas_px"] = view.draw_grid(picture, box)
        return info, picture

    def measure(
        self, project: str, points: list[list[int]] | None, region: list[int] | None, text_layers: list[str] | None
    ) -> dict:
        p = self.project(project)
        state = p.state
        image = p.render(state)
        out: dict = {}
        if points:
            out["points"] = view.sample_points(image, points)
        if text_layers:
            editor = Editor(p, self.workspace)
            out["text"] = [view.text_contrast(p, state, editor.layer(r)) for r in text_layers]
        if region or not out:
            out["stats"] = view.region_stats(image, view.clip_region(region, *image.size))
        return out

    def history(self, project: str, action: str, to: str | int | None = None) -> dict:
        p = self.project(project)
        cursor = p.index["cursor"]
        if action in ("undo", "redo"):
            p.move_to(cursor + (-1 if action == "undo" else 1))
        elif action in ("go_to", "checkpoint"):
            if to is None:
                raise ImagoError(f"{action} needs 'to'")
            if action == "go_to":
                p.move_to(p.find_step(to))
            else:
                p.checkpoint(str(to))
        steps = [s | ({"current": True} if s is p.current else {}) for s in p.steps]
        return {"steps": steps[-50:], **({"earlier_steps": len(steps) - 50} if len(steps) > 50 else {})}

    def export(
        self,
        project: str,
        path: str,
        quality: int = 92,
        width: int | None = None,
        height: int | None = None,
        layers: list[str] | None = None,
        background: str = "#ffffff",
        overwrite: bool = False,
    ) -> dict:
        p = self.project(project)
        target = self.workspace.resolve(path)
        kind = FORMATS.get(target.suffix.lower())
        if not kind:
            raise ImagoError(f"unknown format '{target.suffix}'; use one of {', '.join(FORMATS)}")
        if target.exists() and not overwrite:
            raise ImagoError(f"'{path}' already exists; pass overwrite=true to replace it")
        if not 1 <= quality <= 100:
            raise ImagoError("quality is 1 to 100")
        state = Editor(p, self.workspace).isolated(layers) if layers else p.state
        image = p.render(state)
        if width or height:
            k = min(s / o for s, o in ((width, image.width), (height, image.height)) if s)
            size = max(1, round(image.width * k)), max(1, round(image.height * k))
            if size[0] * size[1] > m.MAX_PIXELS or k <= 0:
                raise ImagoError("the export size is out of range")
            image = image.convert("RGBa").resize(size, Image.Resampling.LANCZOS).convert("RGBA")
        opaque = image.getchannel("A").getextrema()[0] == 255
        notes = []
        if kind == "JPEG" and not opaque:
            try:
                base = Image.new("RGBA", image.size, m.rgba(background)[:3] + (255,))
            except ValueError:
                raise ImagoError(f"'{background}' is not a color") from None
            image = Image.alpha_composite(base, image)
            notes.append(f"JPEG has no transparency; transparent areas were filled with {background}")
            opaque = True
        if opaque:
            image = image.convert("RGB")
        options: dict = {"icc_profile": ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()}
        if kind in ("JPEG", "WEBP"):
            options["quality"] = quality
        if kind == "JPEG" and quality >= 90:
            options["subsampling"] = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        data = io.BytesIO()
        image.save(data, kind, **options)
        target.write_bytes(data.getvalue())
        out = {"path": str(target), "size": list(image.size), "bytes": len(data.getvalue()), "transparency": not opaque}
        return out | ({"warnings": notes} if notes else {})


def _label(ops: list) -> str:
    names = [getattr(o, "name", None) or getattr(o, "layer", None) for o in ops]
    text = ", ".join(f"{o.op} {n}" if n else o.op for o, n in zip(ops, names, strict=True))
    return text if len(text) <= 160 else text[:157] + "..."


def _warnings(state: m.State, touched: list[m.Layer], asset) -> list[str]:
    out = []
    for layer in touched:
        box = layer_bounds(layer, asset)
        if not box:
            continue
        x0, y0, x1, y1 = box
        if x1 <= 0 or y1 <= 0 or x0 >= state.width or y0 >= state.height:
            out.append(f"{layer.id} '{layer.name}' is entirely outside the canvas")
        elif isinstance(layer.content, m.Text) and (x0 < 0 or y0 < 0 or x1 > state.width or y1 > state.height):
            out.append(f"{layer.id} '{layer.name}': the text runs past the canvas edge")
    return out

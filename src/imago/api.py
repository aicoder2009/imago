"""What agents can do, independent of how they connect. The MCP server and the CLI both call this."""

from __future__ import annotations

import base64
import gc
import io
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps
from pydantic import ValidationError

from . import cull, lut, psd, raw, view
from . import merge as merging
from . import model as m
from .develop import chosen_settings, develop, try_looks
from .enlarge import enlarge
from .errors import ImagoError
from .ops import Editor, explain, parse_ops, run_ops
from .render import layer_bounds, lone_photo
from .store import Project, Workspace, read_photo

PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".heif", ".psd"} | raw.EXTENSIONS
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF"}


BATCH_LIMIT = 40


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
        layers, notes = None, []
        try:
            if image:
                if background:
                    raise ImagoError("background is for empty canvases; use add_fill and reorder instead")
                source = self.workspace.resolve(image)
                if source.suffix.lower() == ".psd":
                    size, layers, notes = psd.load(source)
                    photo, state = None, m.State(width=size[0], height=size[1])
                    if not layers:  # A flat file saved by another program.
                        photo, layers = read_photo(source), None
                else:
                    photo = read_photo(source)
                    state = m.State(width=photo.width, height=photo.height)
            else:
                photo = None
                state = m.State(width=width, height=height)
                if background:
                    fill = m.Fill(color=background)
                    state.layers.append(m.Layer(id="L1", name="background", content=fill))
                    state.next_id = 2
        except ValidationError as e:
            raise ImagoError(explain(e)) from None
        self._open.pop(path, None)
        created = Project.create(
            path, state, f"open {source.name}" if image else f"new {width}x{height} canvas", photo, layers
        )
        self._open[path] = created
        report = {"project": str(path), **view.describe(created)}
        return report | ({"warnings": notes} if notes else {})

    def browse(self, folder: str = ".", offset: int = 0, limit: int = 24) -> tuple[dict, Image.Image | None]:
        """List the photos in a folder, with camera facts and thumbnails."""
        where = self.workspace.resolve(folder)
        if not where.is_dir():
            raise ImagoError(f"'{folder}' is not a folder")
        files = sorted(p for p in where.iterdir() if p.suffix.lower() in PICTURES and p.is_file())
        listing, thumbs = [], []
        for path in files[offset : offset + limit]:
            facts, thumb = _peek(path, self.workspace)
            listing.append({"file": path.name, **{k: v for k, v in facts.items() if v}})
            thumbs.append((path.name, thumb))
        info = {"folder": str(where), "photos": len(files), "showing": listing}
        if offset + limit < len(files):
            info["next_offset"] = offset + limit
        info["projects"] = sorted(p.name for p in where.iterdir() if (p / "project.json").is_file())
        return info, view.contact_sheet(thumbs) if thumbs else None

    def cull(
        self, images: list[str], progress: Callable[[str], None] = lambda line: None
    ) -> tuple[dict, list[tuple[str, Image.Image]]]:
        """Judge each photo for softness, exposure and near repeats. Reads originals and changes nothing."""
        files = self._find(images)
        photos, failed = [], []
        for i, path in enumerate(files, 1):
            try:
                facts, thumb = _peek(path, self.workspace)
                picture = raw.full_preview(path) if raw.is_raw(path) else None
                picture = picture or read_photo_preview(path)
                photos.append(
                    {
                        "file": path.name,
                        "taken": facts.get("taken"),
                        "blur": cull.blur(picture),
                        "faults": cull.exposure(picture),
                        "signature": cull.signature(picture),
                        "thumb": thumb or view.fit_to(picture.convert("RGBA"), 600),
                    }
                )
            except (ImagoError, OSError, ValueError) as e:
                failed.append({"file": path.name, "error": str(e)})
            progress(f"{i}/{len(files)} {path.name}")
        photos.sort(key=lambda p: (p["taken"] or "", p["file"]))
        report, thumbs = [], []
        for members in cull.group(photos):
            best = min(members, key=lambda i: (bool(photos[i]["faults"]), photos[i]["blur"]))
            for i in members:
                photo = photos[i]
                notes = [*photo["faults"], *(["may be soft"] if photo["blur"] > cull.SOFT else [])]
                if i != best:
                    notes.append(f"near repeat of {photos[best]['file']}")
                entry = {"file": photo["file"], "keep": i == best and not notes, "blur": photo["blur"]}
                report.append(entry | ({"notes": notes} if notes else {}))
                thumbs.append((f"{'keep' if entry['keep'] else 'check'}  {photo['file']}", photo["thumb"]))
        info = {"photos": len(report), "keep": sum(e["keep"] for e in report), "report": report}
        return info | ({"failed": failed} if failed else {}), thumbs

    def merge(self, kind: str, images: list[str], output: str, overwrite: bool = False) -> tuple[dict, Image.Image]:
        """One picture from several. RAW files are developed with their starting settings first."""
        files = self._find(images)
        target = self.workspace.resolve(output)
        if target.suffix.lower() not in FORMATS:
            raise ImagoError(f"unknown format '{target.suffix}'; use one of {', '.join(FORMATS)}")
        if target in files or (target.exists() and not overwrite):
            raise ImagoError(f"'{output}' already exists; pick another name")
        pictures, exif = [], None
        for path in files:
            with tempfile.TemporaryDirectory() as scratch:
                photo = read_photo(path)
                state = m.State(width=photo.width, height=photo.height)
                p = Project.create(Path(scratch).resolve() / "p", state, "open", photo)
                pictures.append(np.asarray(p.render().convert("RGB")))
                exif = exif or _exif(p.state)
            gc.collect()
        joined = Image.fromarray(merging.merge(kind, pictures)).convert("RGBA")
        report = _save(joined, target, 95, None, None, "#ffffff", exif)
        return {"merged": [f.name for f in files], **report}, view.fit_to(joined, 1024)

    def batch(
        self,
        images: list[str],
        output: str,
        ops: list[Any] | None = None,
        look_from: str | None = None,
        format: str = "jpg",
        quality: int = 92,
        width: int | None = None,
        height: int | None = None,
        overwrite: bool = False,
    ) -> tuple[dict, Image.Image | None]:
        """Give up to 40 photos the same edits, export each one and show them on a contact sheet."""
        info, thumbs = self.batch_all(
            images, output, ops, look_from, format, quality, width, height, overwrite, limit=BATCH_LIMIT
        )
        return info, view.contact_sheet(thumbs) if thumbs else None

    def batch_all(
        self,
        images: list[str],
        output: str,
        ops: list[Any] | None = None,
        look_from: str | None = None,
        format: str = "jpg",
        quality: int = 92,
        width: int | None = None,
        height: int | None = None,
        overwrite: bool = False,
        skip_existing: bool = False,
        limit: int | None = None,
        progress: Callable[[str], None] = lambda line: None,
    ) -> tuple[dict, list[tuple[str, Image.Image]]]:
        """Give photos the same edits and export each one. Returns a report and a thumbnail of each result."""
        steps = list(ops or [])
        if look_from:
            photo = next((x for x in self.project(look_from).state.layers if isinstance(x.content, m.Raster)), None)
            if photo is None:
                raise ImagoError(f"'{look_from}' has no photo to copy settings from")
            settings = chosen_settings(photo.content)
            if settings.get("lut"):
                settings["lut"]["file"] = str(self.project(look_from).path / "assets" / settings["lut"]["file"])
            steps.insert(0, {"op": "develop", "settings": settings})
        if not steps:
            raise ImagoError("give ops, look_from, or both")
        parse_ops(steps)
        if f".{format}" not in FORMATS:
            raise ImagoError(f"unknown format '{format}'; use one of {', '.join(f[1:] for f in FORMATS)}")
        files = self._find(images)
        if limit and len(files) > limit:
            raise ImagoError(f"that matches {len(files)} photos; do at most {limit} per call")
        target = self.workspace.resolve(output)
        stems = [f.stem for f in files]
        done, failed, thumbs, skipped = [], [], [], 0
        for i, path in enumerate(files, 1):
            name = path.stem if stems.count(path.stem) == 1 else f"{path.stem}-{path.suffix[1:].lower()}"
            out = target / f"{name}.{format}"
            if out.exists() and skip_existing:
                skipped += 1
                continue
            try:
                if out == path:
                    raise ImagoError("the output folder holds the original; pick another folder")
                if out.exists() and not overwrite:
                    raise ImagoError(f"'{out.name}' already exists; allow overwriting to replace it")
                written, thumb = self._develop_file(path, steps, out, quality, width, height)
                done.append({"from": path.name, "to": out.name, "size": written["size"]})
                thumbs.append((out.name, thumb))
            except ImagoError as e:
                failed.append({"from": path.name, "error": str(e)})
            progress(f"{i}/{len(files)} {path.name}{' failed' if failed and failed[-1]['from'] == path.name else ''}")
            # A project and its renderer refer to each other, and hold hundreds of megabytes until collected.
            gc.collect()
        info = {"folder": str(target), "exported": done, **({"failed": failed} if failed else {})}
        return info | ({"skipped_existing": skipped} if skipped else {}), thumbs

    def _develop_file(
        self, path: Path, steps: list, out: Path, quality: int, width: int | None, height: int | None
    ) -> tuple[dict, Image.Image]:
        """Edit one photo in a throwaway project and export it."""
        with tempfile.TemporaryDirectory() as scratch:
            room = Workspace([Path(scratch)])
            photo = read_photo(path)
            p = Project.create(room.roots[0] / "p", m.State(width=photo.width, height=photo.height), "open", photo)
            editor = Editor(p, self.workspace)
            run_ops(editor, parse_ops(steps))
            result = p.render(editor.state)
            exif = _exif(editor.state)
            return _save(result, out, quality, width, height, "#ffffff", exif), view.fit_to(result, 600)

    def _find(self, patterns: list[str], kinds: set[str] = PICTURES) -> list[Path]:
        """Expand file names and patterns such as shoot/*.CR3, in order and without repeats."""
        found: dict[Path, None] = {}
        for pattern in patterns:
            folder, name = os.path.split(pattern)
            where = self.workspace.resolve(folder or ".")
            wild = any(c in name for c in "*?[")
            matches = sorted(where.glob(name)) if wild and where.is_dir() else [where / name]
            matches = [p for p in matches if p.suffix.lower() in kinds] if wild else matches
            if not matches:
                raise ImagoError(f"nothing usable matches '{pattern}'")
            found |= dict.fromkeys(self.workspace.resolve(str(p)) for p in matches)
        return list(found)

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

    def try_luts(self, project: str, patterns: list[str]) -> tuple[dict, Image.Image]:
        """A contact sheet of the photo under each LUT, next to the photo without one."""
        p = self.project(project)
        content = next((x.content for x in p.state.layers if isinstance(x.content, m.Raster)), None)
        if content is None:
            raise ImagoError("there is no photo to try LUTs on")
        files = self._find(patterns, lut.EXTENSIONS)
        looks = [None, *(lut.read(f) for f in files)]
        pictures = try_looks(p.light(content), content, looks, 600)
        sheet = view.contact_sheet(list(zip(["no LUT", *(f.stem for f in files)], pictures, strict=True)), 380)
        return {"luts": [str(f) for f in files]}, sheet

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
        bits: Literal[8, 16] = 8,
        enhance: bool = False,
    ) -> dict:
        p = self.project(project)
        target = self.workspace.resolve(path)
        layered = target.suffix.lower() == ".psd"
        if not (layered or target.suffix.lower() in FORMATS):
            raise ImagoError(f"unknown format '{target.suffix}'; use one of {', '.join(FORMATS)}, .psd")
        if target.exists() and not overwrite:
            raise ImagoError(f"'{path}' already exists; allow overwriting to replace it")
        if layered:
            if width or height or layers or bits == 16 or enhance:
                raise ImagoError("a PSD is the whole project at its own size, in 8 bits")
            return psd.save(p, p.state, target)
        if not 1 <= quality <= 100:
            raise ImagoError("quality is 1 to 100")
        state = Editor(p, self.workspace).isolated(layers) if layers else p.state
        larger = (width or 0) > p.state.width or (height or 0) > p.state.height
        if enhance and (bits == 16 or not larger):
            raise ImagoError("enhance is for 8-bit exports with a width or height larger than the canvas")
        if bits == 16:
            return _export_16_bit(p, state, target, width, height)
        return _save(p.render(state), target, quality, width, height, background, _exif(state), enhance)


def read_photo_preview(path: Path) -> Image.Image:
    """An ordinary picture as it is, or a RAW file developed, when it holds no preview of its own."""
    photo = read_photo(path)
    if photo.pixels:
        return photo.pixels
    return Image.fromarray(
        np.rint(np.clip(photo.linear * 2**photo.shot.baseline, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)
    )


def _exif(state: m.State) -> bytes | None:
    """The camera facts of the bottom photo."""
    found = next((x.content.exif for x in state.layers if isinstance(x.content, m.Raster) and x.content.exif), None)
    return base64.b64decode(found) if found else None


def _peek(path: Path, workspace: Workspace) -> tuple[dict, Image.Image | None]:
    """Facts and a thumbnail, without fully decoding the photo. Unreadable files are listed as such."""
    try:
        path = workspace.resolve(str(path))
        if raw.is_raw(path):
            return raw.peek(path)
        with Image.open(path) as image:
            size, exif = image.size, image.getexif()
            if size[0] * size[1] > m.MAX_PIXELS:
                return {"size": list(size), "error": "too large to open"}, None
            image.draft("RGB", (600, 600))
            thumb = ImageOps.exif_transpose(image)
            thumb.thumbnail((600, 600))
            turned = exif.get(0x0112, 1) >= 5
            return {**raw.exif_facts(exif), "size": list(size[::-1] if turned else size)}, thumb.convert("RGBA")
    except (ImagoError, OSError, ValueError, SyntaxError) as e:
        return {"error": str(e)}, None


def _save(
    image: Image.Image,
    target: Path,
    quality: int,
    width: int | None,
    height: int | None,
    background: str,
    exif: bytes | None = None,
    enhance: bool = False,
) -> dict:
    """Encode a finished picture."""
    kind = FORMATS[target.suffix.lower()]
    if width or height:
        k = min(s / o for s, o in ((width, image.width), (height, image.height)) if s)
        size = max(1, round(image.width * k)), max(1, round(image.height * k))
        if size[0] * size[1] > m.MAX_PIXELS or k <= 0:
            raise ImagoError("the export size is out of range")
        if enhance and k > 1:
            if image.getchannel("A").getextrema()[0] < 255:
                raise ImagoError("enhance works on pictures without transparency")
            image = enlarge(image, size).convert("RGBA")
        else:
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
    if exif:
        options["exif"] = exif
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


def _export_16_bit(p: Project, state: m.State, target: Path, width: int | None, height: int | None) -> dict:
    """Write a developed photo with full tonal precision, skipping the 8-bit compositor."""
    if target.suffix.lower() not in (".tif", ".tiff", ".png"):
        raise ImagoError("16-bit export needs .tif or .png")
    layer = lone_photo(state)
    simple = (
        layer
        and not (layer.mask or layer.filters)
        and layer.matrix[:2] == [1, 0]
        and layer.matrix[3:5] == [0, 1]
        and all(float(v).is_integer() for v in layer.matrix)
    )
    if simple:
        c = layer.content
        x, y = round(-layer.matrix[2]), round(-layer.matrix[5])
        simple = x >= 0 and y >= 0 and x + state.width <= c.width and y + state.height <= c.height
        simple = simple and (c.raw or p.asset(c.asset).convert("RGBA").getchannel("A").getextrema()[0] == 255)
    if not simple:
        raise ImagoError("16-bit export works on one developed and optionally cropped photo; other layers are 8-bit")
    rgb = develop(p.light(c), c, p.asset, p.lut)[y : y + state.height, x : x + state.width]
    if width or height:
        k = min(s / o for s, o in ((width, state.width), (height, state.height)) if s)
        if k > 1:
            raise ImagoError("16-bit export does not enlarge; leave out width and height")
        size = max(1, round(state.width * k)), max(1, round(state.height * k))
        rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(target.suffix, np.rint(rgb[..., ::-1] * 65535).astype(np.uint16))
    if not ok:
        raise ImagoError("could not encode the 16-bit file")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data.tobytes())
    out = {"path": str(target), "size": [rgb.shape[1], rgb.shape[0]], "bytes": len(data), "transparency": False}
    return out | {"bits": 16, "color_space": "sRGB"}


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

"""Every edit an agent can make.

Each operation is a small validated record with a `run` method. No operation changes imported
pixels: painting, healing and cloning add layers, and erasing edits masks.
"""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageFilter, ImageOps
from pydantic import Field, TypeAdapter, ValidationError, model_validator

from . import develop, lens, lut, presets, raw, select, upright, vision
from . import geometry as geo
from . import model as m
from .errors import ImagoError
from .render import layer_outline, local_box
from .store import Project, Workspace, read_photo
from .text import is_font_file, missing_glyphs

LayerRef = Annotated[str, Field(description="layer id or unique name")]
Size = Annotated[float, Field(gt=0, le=m.MAX_SIDE)]


def anchor_factors(anchor: str) -> tuple[float, float]:
    """Where an anchor sits in a box, as fractions of its width and height."""
    fx = 0.0 if "left" in anchor else 1.0 if "right" in anchor else 0.5
    fy = 0.0 if "top" in anchor else 1.0 if "bottom" in anchor else 0.5
    return fx, fy


def explain(e: ValidationError) -> str:
    parts = []
    for err in e.errors()[:5]:
        where = ".".join(str(p) for p in err["loc"])
        parts.append(f"{where}: {err['msg']}" if where else err["msg"])
    return "; ".join(parts)


class Editor:
    """A draft of the next state. Nothing is saved until the whole batch has succeeded."""

    def __init__(self, project: Project, workspace: Workspace):
        self.project, self.workspace = project, workspace
        self.state = project.state
        self.notes: list[str] = []

    @property
    def size(self) -> tuple[int, int]:
        return self.state.width, self.state.height

    def layer(self, ref: str) -> m.Layer:
        layers = self.state.layers
        for match in ([x for x in layers if x.id == ref], [x for x in layers if x.name == ref]):
            if len(match) == 1:
                return match[0]
            if match:
                raise ImagoError(f"{len(match)} layers are named '{ref}'; use an id: {', '.join(x.id for x in match)}")
        listing = ", ".join(f"{x.id} '{x.name}'" for x in layers) or "none"
        raise ImagoError(f"no layer '{ref}'. Layers: {listing}")

    def new_id(self, prefix: str) -> str:
        self.state.next_id += 1
        return f"{prefix}{self.state.next_id - 1}"

    def add(self, content: m.Content, name: str, above: str | None = None, **fields: Any) -> m.Layer:
        layer = m.Layer(id=self.new_id("L"), name=name, content=content, **fields)
        index = self.state.layers.index(self.layer(above)) + 1 if above else len(self.state.layers)
        self.state.layers.insert(index, layer)
        return layer

    def selection(self) -> Image.Image | None:
        return self.project.asset(self.state.selection) if self.state.selection else None

    def need_selection(self) -> Image.Image:
        mask = self.selection()
        if mask is None:
            raise ImagoError("this needs an active selection; run a select_* op first")
        return mask

    def set_selection(self, mask: Image.Image, mode: str = "replace", feather: float = 0) -> None:
        if feather:
            mask = mask.filter(ImageFilter.GaussianBlur(feather))
        old = self.selection()
        if mode == "add" and old:
            mask = ImageChops.lighter(old, mask)
        elif mode == "subtract":
            mask = ImageChops.multiply(self.need_selection(), ImageOps.invert(mask))
        elif mode == "intersect":
            mask = ImageChops.multiply(self.need_selection(), mask)
        if mask.getextrema()[1] < 8:
            raise ImagoError("the resulting selection is empty")
        self.state.selection = self.project.put(mask)

    def composite(self, sample: str | None = None) -> Image.Image:
        """The visible result, or one layer alone."""
        if sample is None:
            return self.project.render(self.state)
        return self.project.render(self.isolated([sample]))

    def isolated(self, refs: list[str]) -> m.State:
        ids = {self.layer(r).id for r in refs}
        copy = self.state.model_copy(deep=True)
        copy.layers = [x for x in copy.layers if x.id in ids]
        for x in copy.layers:
            x.visible = True
        return copy

    def add_pixels(self, image: Image.Image, name: str, above: str | None = None, **fields: Any) -> m.Layer:
        """Store a canvas-sized RGBA image as a layer trimmed to what it contains."""
        box = image.getchannel("A").getbbox()
        if box is None:
            raise ImagoError("the result would be completely transparent")
        part = image.crop(box)
        content = m.Raster(asset=self.project.put(part), width=part.width, height=part.height)
        return self.add(content, name, above, matrix=geo.flat(geo.translate(box[0], box[1])), **fields)

    def keep_lut(self, wanted: dict, current: m.Lut | None) -> dict:
        """Copy a LUT into the project, or change how the current one is used."""
        file = wanted.get("file")
        if not file or (current and file == current.file):
            if not current:
                raise ImagoError("lut needs the path of a file; the photo has no LUT yet")
            return current.model_dump() | {k: v for k, v in wanted.items() if v is not None}
        path = self.workspace.resolve(file)
        table = lut.load(path) if path.suffix == ".npz" else lut.read(path)
        if lut.expects_log(table):
            self.notes.append(
                "this LUT crushes darks and blows out lights in a normal photo; it is probably made for log video"
            )
        return {"amount": 100, **wanted, "file": self.project.put_lut(table), "name": wanted.get("name") or path.stem}

    def warp_mask(self, name: str, matrix: np.ndarray, size: tuple[int, int], outside: int | None = None) -> str:
        """Carry a mask along with whatever it belongs to."""
        arr = np.asarray(self.project.asset(name))
        if outside is None:
            rim = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
            outside = 255 if np.median(rim) > 127 else 0
        shifted = geo.translate(-0.5, -0.5) @ matrix @ geo.translate(0.5, 0.5)
        out = cv2.warpPerspective(arr, shifted, size, flags=cv2.INTER_LINEAR, borderValue=outside)
        return self.project.put(Image.fromarray(out))

    def warp_layer(self, layer: m.Layer, matrix: np.ndarray, size: tuple[int, int] | None = None) -> None:
        size = size or self.size
        covers_canvas = isinstance(layer.content, m.Fill | m.AdjustmentContent)
        if not covers_canvas:
            layer.matrix = geo.flat(matrix @ geo.mat(layer.matrix))
        if layer.mask:
            layer.mask = self.warp_mask(layer.mask, matrix, size)
        for f in layer.filters:
            if f.mask:
                f.mask = self.warp_mask(f.mask, matrix, size)

    def warp_canvas(self, matrix: np.ndarray, width: int, height: int, scale: float = 1.0) -> None:
        m.State(width=width, height=height)  # Checks the limits before any work is done.
        for layer in self.state.layers:
            self.warp_layer(layer, matrix, (width, height))
            if scale != 1:
                self._scale_effects(layer, scale)
        if self.state.selection:
            self.state.selection = self.warp_mask(self.state.selection, matrix, (width, height), 0)
        self.state.width, self.state.height = width, height

    @staticmethod
    def _scale_effects(layer: m.Layer, k: float) -> None:
        for f in layer.filters:
            if isinstance(f.filter, m.MotionBlur):
                f.filter.length = min(max(f.filter.length * k, 1.01), 1000)
            elif isinstance(f.filter, m.Median):
                f.filter.radius = min(max(round(f.filter.radius * k), 1), 25)
            elif isinstance(f.filter, m.GaussianBlur | m.Sharpen | m.HighPass):
                f.filter.radius = min(max(f.filter.radius * k, 0.01), 250)
            elif isinstance(f.filter, m.Pixelate):
                f.filter.size = min(max(f.filter.size * k, 2), 2000)
        if layer.shadow:
            s = layer.shadow
            s.dx, s.dy, s.blur = s.dx * k, s.dy * k, min(s.blur * k, 1000)
        if layer.outline:
            layer.outline.width = min(layer.outline.width * k, 500)

    def revalidate(self) -> None:
        self.state = m.State.model_validate(self.state.model_dump())

    def check_font(self, t: m.Text) -> None:
        if t.font and is_font_file(t.font):
            t.font = str(self.workspace.resolve(t.font))
        local_box(t)  # Lays the text out, so an impossible size or empty text fails here.
        if missing := missing_glyphs(t):
            self.notes.append(f"the font has no glyphs for: {missing[:40]}. Choose a font that covers them.")


# --- Creating layers -------------------------------------------------------------------------


class NewLayer(m.Strict):
    name: str | None = Field(None, description="give one to refer to the layer later in the same batch")
    above: LayerRef | None = Field(None, description="insert right above this layer; default is the top")
    opacity: float = Field(100, ge=0, le=100)
    blend: m.Blend = "normal"
    clip: bool = Field(False, description="show only inside the shape of the layer below")

    def common(self) -> dict:
        return {"above": self.above, "opacity": self.opacity, "blend": self.blend, "clip": self.clip}


class AddImage(NewLayer):
    """Place an image or camera RAW file as a layer."""

    op: Literal["add_image"]
    path: str
    x: float = 0
    y: float = 0
    width: Size | None = Field(None, description="give one side to keep proportions")
    height: Size | None = None
    fit: Literal["contain", "cover", "stretch"] = Field(
        "contain", description="how to use the box when both width and height are given; cover crops with a mask"
    )

    def run(self, ed: Editor) -> None:
        path = ed.workspace.resolve(self.path)
        image = read_photo(path)
        kx = self.width / image.width if self.width else None
        ky = self.height / image.height if self.height else None
        kx, ky = kx or ky or 1.0, ky or kx or 1.0
        x, y, mask = self.x, self.y, None
        if self.width and self.height and self.fit != "stretch":
            kx = ky = max(kx, ky) if self.fit == "cover" else min(kx, ky)
            x += (self.width - image.width * kx) / 2
            y += (self.height - image.height * ky) / 2
            box = (self.x, self.y, self.width, self.height)
            if self.fit == "cover" and box != (0, 0, *ed.size):
                mask = ed.project.put(select.draw(ed.size, "rect", box))
        content = ed.project.add_photo(image)
        matrix = geo.translate(x, y) @ geo.scale(kx, ky)
        ed.add(content, self.name or path.stem, matrix=geo.flat(matrix), mask=mask, **self.common())


class AddText(NewLayer, m.TextFields):
    """Add a text layer. x,y is where the anchor point goes."""

    op: Literal["add_text"]
    x: float
    y: float

    def run(self, ed: Editor) -> None:
        content = m.Text(**{k: getattr(self, k) for k in m.TextFields.model_fields})
        ed.check_font(content)
        ed.add(
            content,
            self.name or self.text.split("\n")[0][:30],
            matrix=geo.flat(geo.translate(self.x, self.y)),
            **self.common(),
        )


class AddShape(NewLayer):
    """Add a vector shape: rect or ellipse from x,y,width,height; polygon or line from points."""

    op: Literal["add_shape"]
    shape: Literal["rect", "ellipse", "polygon", "line"]
    x: float = 0
    y: float = 0
    width: Size | None = None
    height: Size | None = None
    points: list[m.Point] | None = Field(None, description="canvas coordinates")
    fill: m.Color | None = None
    stroke: m.Color | None = None
    stroke_width: float = Field(4, ge=0, le=2000, description="drawn inside the edge of rect and ellipse")
    radius: float = Field(0, ge=0, description="corner radius, rect only")
    arrow: bool = Field(False, description="line only: arrowhead at the last point")

    @model_validator(mode="after")
    def _complete(self):
        if self.shape in ("rect", "ellipse"):
            if not (self.width and self.height):
                raise ValueError(f"{self.shape} needs width and height")
        elif len(self.points or []) < (2 if self.shape == "line" else 3):
            raise ValueError(f"{self.shape} needs points")
        if not (self.stroke if self.shape == "line" else self.fill or self.stroke):
            raise ValueError("line needs a stroke color" if self.shape == "line" else "give a fill or stroke color")
        return self

    def run(self, ed: Editor) -> None:
        x, y, w, h, pts = self.x, self.y, self.width or 0, self.height or 0, []
        if self.shape in ("polygon", "line"):
            p = np.array(self.points, float)
            x, y = p.min(0).tolist()
            w, h = (p.max(0) - p.min(0)).tolist()
            pts = (p - [x, y]).tolist()
        content = m.Shape(
            shape=self.shape, width=w, height=h, points=pts, fill=self.fill, stroke=self.stroke,
            stroke_width=self.stroke_width if self.stroke else 0, radius=self.radius, arrow=self.arrow,
        )  # fmt: skip
        ed.add(content, self.name or self.shape, matrix=geo.flat(geo.translate(x, y)), **self.common())


class AddFill(NewLayer):
    """Add a solid color or gradient. Limited to the active selection if there is one."""

    op: Literal["add_fill"]
    color: m.Color | None = None
    gradient: m.Gradient | None = None
    use_selection: bool = True

    @model_validator(mode="after")
    def _one(self):
        m.Fill(color=self.color, gradient=self.gradient)
        return self

    def run(self, ed: Editor) -> None:
        mask = ed.state.selection if self.use_selection else None
        content = m.Fill(color=self.color, gradient=self.gradient)
        ed.add(content, self.name or ("gradient" if self.gradient else "fill"), mask=mask, **self.common())


class AddAdjustment(NewLayer):
    """Add a layer that recolors everything beneath it (or, with clip, only the layer below).
    Limited to the active selection if there is one."""

    op: Literal["add_adjustment"]
    adjustment: m.Adjustment
    use_selection: bool = True

    def run(self, ed: Editor) -> None:
        mask = ed.state.selection if self.use_selection else None
        content = m.AdjustmentContent(adjustment=self.adjustment)
        ed.add(content, self.name or self.adjustment.type, mask=mask, **self.common())


class Paint(NewLayer):
    """Paint brush strokes on a new layer."""

    op: Literal["paint"]
    strokes: list[Annotated[list[m.Point], Field(min_length=1)]] = Field(min_length=1)
    color: m.Color
    size: float = Field(20, ge=1, le=4000)
    hardness: float = Field(80, ge=0, le=100)

    def run(self, ed: Editor) -> None:
        mask = select.brush(ed.size, self.strokes, self.size, self.hardness)
        r, g, b, a = m.rgba(self.color)
        image = Image.new("RGBA", ed.size, (r, g, b, 0))
        image.putalpha(mask.point(lambda v: round(v * a / 255)))
        ed.add_pixels(image, self.name or "paint", **self.common())


def _around(mask: Image.Image, pad: int) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = mask.getbbox()
    return max(0, x0 - pad), max(0, y0 - pad), min(mask.width, x1 + pad), min(mask.height, y1 + pad)


def _add_patch(ed: Editor, box, patch: np.ndarray, mask: Image.Image, name: str) -> None:
    image = Image.new("RGBA", ed.size, (0, 0, 0, 0))
    part = Image.fromarray(patch).convert("RGBA")
    part.putalpha(mask.crop(box))
    image.paste(part, box[:2])
    ed.add_pixels(image, name)


class Heal(m.Strict):
    """Fill the selection from its surroundings, on a new layer. For small spots, dust and wires."""

    op: Literal["heal"]
    name: str | None = None

    def run(self, ed: Editor) -> None:
        mask = ed.need_selection()
        x0, y0, x1, y1 = mask.getbbox()
        if (x1 - x0) * (y1 - y0) > 4_000_000:
            raise ImagoError("heal works on small areas; use clone to cover something this large")
        box = _around(mask, 24)
        rgb = np.asarray(ed.composite().crop(box).convert("RGB"))
        hole = (np.asarray(mask.crop(box)) > 0).astype(np.uint8)
        if hole.all():
            raise ImagoError("the selection covers the whole canvas, so nothing is left to heal from")
        _add_patch(
            ed, box, cv2.inpaint(np.ascontiguousarray(rgb), hole, 5, cv2.INPAINT_TELEA), mask, self.name or "heal"
        )


class Remove(m.Strict):
    """Take away what is selected and make up what was behind it, on a new layer. For people, signs, wires and
    other things in the way. Select a little more than the object, including its shadow."""

    op: Literal["remove"]
    name: str | None = None

    def run(self, ed: Editor) -> None:
        mask = ed.need_selection()
        picture = np.ascontiguousarray(np.asarray(ed.composite().convert("RGB")))
        wanted = np.asarray(mask)
        if (wanted > 16).mean() > 0.4:
            raise ImagoError("too much is selected; remove works when most of the picture stays")
        patch, soft, box = vision.fill(picture, wanted)
        full = np.zeros(wanted.shape, np.uint8)
        full[box[1] : box[3], box[0] : box[2]] = np.rint(soft * 255)
        _add_patch(ed, box, patch, Image.fromarray(full), self.name or "removed")


class Clone(m.Strict):
    """Cover the selection with pixels copied from elsewhere, on a new layer. Best for removing objects:
    pick an offset where the surroundings look like what should be behind the object."""

    op: Literal["clone"]
    dx: int = Field(description="copy from this far to the right (negative: left)")
    dy: int = Field(description="copy from this far below (negative: above)")
    match_surroundings: bool = Field(True, description="shift the copied colors to blend in at the edges")
    name: str | None = None

    def run(self, ed: Editor) -> None:
        mask = ed.need_selection()
        w, h = ed.size
        x0, y0, x1, y1 = mask.getbbox()
        if x0 + self.dx < 0 or y0 + self.dy < 0 or x1 + self.dx > w or y1 + self.dy > h:
            raise ImagoError(
                f"the source would leave the canvas; dx must be {-x0} to {w - x1} and dy {-y0} to {h - y1}"
            )
        source = ImageChops.offset(mask, self.dx, self.dy)
        if np.minimum(np.asarray(source), np.asarray(mask)).max() > 127:
            ed.notes.append("the clone source overlaps the selection, so part of the original may reappear")
        box = (x0, y0, x1, y1)
        full = ed.composite().convert("RGB")
        patch = np.asarray(full.crop((x0 + self.dx, y0 + self.dy, x1 + self.dx, y1 + self.dy)))
        inner = x0 >= 3 and y0 >= 3 and x1 <= w - 3 and y1 <= h - 3
        if self.match_surroundings and inner and x1 - x0 > 4 and y1 - y0 > 4:
            patch = self._seamless(np.asarray(full), patch, np.asarray(mask.crop(box)), box)
        elif self.match_surroundings:
            ed.notes.append("the selection touches the canvas edge, so clone copied colors without matching them")
        _add_patch(ed, box, patch, mask, self.name or "clone")

    @staticmethod
    def _seamless(full, patch, mask, box) -> np.ndarray:
        x0, y0, x1, y1 = box
        area = full[y0 - 3 : y1 + 3, x0 - 3 : x1 + 3].copy()
        source = area.copy()
        source[3:-3, 3:-3] = patch
        solid = np.zeros(area.shape[:2], np.uint8)
        solid[3:-3, 3:-3] = np.where(mask > 0, 255, 0)
        ys, xs = np.nonzero(solid)
        # seamlessClone centers the mask's bounding box on this point.
        center = (int(xs.min() + (xs.max() - xs.min() + 1) // 2), int(ys.min() + (ys.max() - ys.min() + 1) // 2))
        return np.ascontiguousarray(cv2.seamlessClone(source, area, solid, center, cv2.NORMAL_CLONE)[3:-3, 3:-3])


# --- Changing layers -------------------------------------------------------------------------


class SetLayer(m.Strict):
    """Change layer properties. Only the fields you give change."""

    op: Literal["set_layer"]
    layer: LayerRef
    name: str | None = None
    visible: bool | None = None
    opacity: float | None = Field(None, ge=0, le=100)
    blend: m.Blend | None = None
    clip: bool | None = None

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        for key in ("name", "visible", "opacity", "blend", "clip"):
            if (value := getattr(self, key)) is not None:
                setattr(layer, key, value)


class UpdateContent(m.Strict):
    """Edit what a text, shape, fill or adjustment layer contains, using the field names of the op that
    created it, e.g. {"text": "New", "size": 60} or {"adjustment": {"type": "exposure", "stops": 1}}."""

    op: Literal["update_content"]
    layer: LayerRef
    changes: dict[str, Any]

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        if isinstance(layer.content, m.Raster):
            raise ImagoError("raster layers are changed with develop, transform, masks and filters")
        changes = dict(self.changes)
        if isinstance(layer.content, m.Fill):
            changes = {"color": None, "gradient": None} | changes
        try:
            content = type(layer.content).model_validate(
                layer.content.model_dump() | changes | {"kind": layer.content.kind}
            )
        except ValidationError as e:
            raise ImagoError(explain(e)) from None
        layer.content = content
        if isinstance(content, m.Text):
            ed.check_font(content)


class Transform(m.Strict):
    """Move, scale, rotate, flip or align a layer; its mask follows. Lossless: the original pixels stay.
    Applied in this order: flip, size, rotate, then position."""

    op: Literal["transform"]
    layer: LayerRef
    flip: Literal["horizontal", "vertical"] | None = None
    scale: float | None = Field(None, gt=0, le=1000, description="multiplier around the center")
    width: Size | None = Field(None, description="new bounding box width; one side alone keeps proportions")
    height: Size | None = None
    rotate: float | None = Field(None, description="degrees clockwise, added to the current rotation")
    x: float | None = Field(None, description="new left edge of the bounding box")
    y: float | None = Field(None, description="new top edge of the bounding box")
    dx: float = 0
    dy: float = 0
    align: m.Anchor | None = Field(None, description="align the bounding box to the canvas")
    margin: float = Field(0, description="distance from the canvas edge when aligning")
    corners: list[m.Point] | None = Field(
        None, min_length=4, max_length=4,
        description="perspective: put the content's corners on these canvas points, clockwise from top left; use alone",
    )  # fmt: skip

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        outline = layer_outline(layer, ed.project.asset)
        if outline is None:
            raise ImagoError("this layer covers the whole canvas, so there is nothing to transform")
        if self.corners:
            others = self.model_fields_set - {"op", "layer", "corners"}
            if others:
                raise ImagoError(f"corners cannot be combined with {', '.join(sorted(others))}")
            box = local_box(layer.content)
            if box is None:
                raise ImagoError("this layer has no corners to place")
            ed.warp_layer(layer, geo.quad(box, self.corners) @ np.linalg.inv(geo.mat(layer.matrix)))
            return
        # Everything below builds one canvas-to-canvas matrix, measured on what the layer shows.
        move = np.eye(3)

        def edges() -> tuple[float, float, float, float]:
            p = geo.project(move, outline)
            return (*p.min(0).tolist(), *p.max(0).tolist())

        def around_center(matrix: np.ndarray) -> np.ndarray:
            x0, y0, x1, y1 = edges()
            return geo.about(matrix, (x0 + x1) / 2, (y0 + y1) / 2) @ move

        if self.flip:
            move = around_center(geo.scale(-1, 1) if self.flip == "horizontal" else geo.scale(1, -1))
        if self.scale:
            move = around_center(geo.scale(self.scale, self.scale))
        if self.width or self.height:
            x0, y0, x1, y1 = edges()
            kx = self.width / (x1 - x0) if self.width else None
            ky = self.height / (y1 - y0) if self.height else None
            # Without a position, sizing keeps the top left corner where it is.
            move = geo.about(geo.scale(kx or ky, ky or kx), x0, y0) @ move
        if self.rotate:
            move = around_center(geo.rotate(self.rotate))
        x0, y0, x1, y1 = edges()
        x, y = x0, y0
        if self.align:
            fx, fy = anchor_factors(self.align)
            x = fx * (ed.state.width - (x1 - x0)) + self.margin * (1 - 2 * fx)
            y = fy * (ed.state.height - (y1 - y0)) + self.margin * (1 - 2 * fy)
        x = self.x if self.x is not None else x
        y = self.y if self.y is not None else y
        ed.warp_layer(layer, geo.translate(x - x0 + self.dx, y - y0 + self.dy) @ move)


class Reorder(m.Strict):
    """Move a layer in the stack. Give exactly one destination."""

    op: Literal["reorder"]
    layer: LayerRef
    to: Literal["top", "bottom"] | None = None
    above: LayerRef | None = None
    below: LayerRef | None = None

    @model_validator(mode="after")
    def _one(self):
        if sum(v is not None for v in (self.to, self.above, self.below)) != 1:
            raise ValueError("give exactly one of to, above, below")
        return self

    def run(self, ed: Editor) -> None:
        layer, layers = ed.layer(self.layer), ed.state.layers
        other = ed.layer(self.above or self.below) if not self.to else None
        if other is layer:
            raise ImagoError("a layer cannot be placed relative to itself")
        layers.remove(layer)
        if other:
            layers.insert(layers.index(other) + (1 if self.above else 0), layer)
        else:
            layers.insert(len(layers) if self.to == "top" else 0, layer)


class Duplicate(m.Strict):
    """Copy a layer; the copy goes right above it."""

    op: Literal["duplicate"]
    layer: LayerRef
    name: str | None = None

    def run(self, ed: Editor) -> None:
        source = ed.layer(self.layer)
        copy = source.model_copy(deep=True)
        copy.id = ed.new_id("L")
        copy.name = self.name or f"{source.name} copy"
        ed.state.layers.insert(ed.state.layers.index(source) + 1, copy)


class Delete(m.Strict):
    """Delete layers."""

    op: Literal["delete"]
    layers: list[LayerRef] = Field(min_length=1)

    def run(self, ed: Editor) -> None:
        for layer in [ed.layer(r) for r in self.layers]:
            if layer in ed.state.layers:
                ed.state.layers.remove(layer)


class Merge(m.Strict):
    """Merge layers into one raster layer, at the place of the highest one."""

    op: Literal["merge"]
    layers: list[LayerRef] = Field(min_length=1)
    name: str | None = None

    def run(self, ed: Editor) -> None:
        chosen = [ed.layer(r) for r in self.layers]
        image = ed.project.render(ed.isolated([x.id for x in chosen]))
        top = max(chosen, key=ed.state.layers.index)
        merged = ed.add_pixels(image, self.name or top.name, above=top.id)
        ed.state.layers = [x for x in ed.state.layers if x is merged or x not in chosen]


class SetEffects(m.Strict):
    """Give a layer a drop shadow or outline. Pass null to remove one; omit it to leave it alone."""

    op: Literal["set_effects"]
    layer: LayerRef
    shadow: m.Shadow | None = None
    outline: m.Outline | None = None

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        if isinstance(layer.content, m.AdjustmentContent):
            raise ImagoError("adjustment layers cannot have effects")
        for key in {"shadow", "outline"} & self.model_fields_set:
            setattr(layer, key, getattr(self, key))


class AddFilter(m.Strict):
    """Blur, sharpen, pixelate or add noise to one layer. Limited to the active selection if there is one,
    and removable later. To filter everything visible, merge a copy or filter each layer."""

    op: Literal["add_filter"]
    layer: LayerRef
    filter: m.Filter
    use_selection: bool = True

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        if isinstance(layer.content, m.AdjustmentContent):
            raise ImagoError("adjustment layers cannot be filtered; filter the layer that holds the pixels")
        mask = ed.state.selection if self.use_selection else None
        layer.filters.append(m.LayerFilter(id=ed.new_id("F"), filter=self.filter, mask=mask))


class RemoveFilter(m.Strict):
    """Remove one filter from a layer, or all of them."""

    op: Literal["remove_filter"]
    layer: LayerRef
    filter_id: str | None = Field(None, description="omit to remove all")

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        if self.filter_id and self.filter_id not in [f.id for f in layer.filters]:
            raise ImagoError(f"no filter '{self.filter_id}' on {layer.id}; it has {[f.id for f in layer.filters]}")
        layer.filters = [f for f in layer.filters if self.filter_id and f.id != self.filter_id]


# --- Developing photos -----------------------------------------------------------------------


def _photo_layer(ed: Editor, ref: str | None) -> m.Layer:
    if ref is None:
        layer = next((x for x in ed.state.layers if isinstance(x.content, m.Raster)), None)
        if layer is None:
            raise ImagoError("there is no photo layer to develop")
        return layer
    layer = ed.layer(ref)
    if not isinstance(layer.content, m.Raster):
        raise ImagoError(f"{layer.id} is a {layer.content.kind} layer; develop works on photos")
    return layer


class DevelopPhoto(m.Strict):
    """Develop a photo as in Lightroom. Works on RAW, JPEG, PNG and other pictures; RAW files hold more
    highlight and shadow detail to recover. Only the settings you give change, and nothing is baked in."""

    op: Literal["develop"]
    layer: LayerRef | None = Field(None, description="default: the bottom photo")
    settings: m.Develop = Field(default_factory=m.Develop)
    auto: bool = Field(False, description="first set exposure, highlights, shadows, whites and blacks automatically")
    kelvin: float | None = Field(None, ge=2000, le=15000, description="RAW only: set white balance; higher is warmer")
    neutral_point: m.Point | None = Field(None, description="canvas point that should be gray; sets white balance")
    reset: bool = Field(False, description="start again from the default settings")
    preset: str | None = Field(
        None, description="path of a Lightroom .xmp preset or sidecar; settings given here win over it"
    )

    def run(self, ed: Editor) -> None:
        layer = _photo_layer(ed, self.layer)
        content = layer.content
        if self.kelvin and self.neutral_point:
            raise ImagoError("give kelvin or neutral_point, not both")
        current = content.develop
        if self.reset:
            current = develop.raw_defaults(content.raw.iso) if content.raw else m.Develop()
        changes = self.settings.model_dump(exclude_unset=True)
        balance = None
        if self.preset:
            found = presets.load(ed.workspace.resolve(self.preset))
            wanted = found["settings"]
            if content.raw and content.raw.kelvin and found["kelvin"]:
                balance = develop.kelvin_settings(content.raw.kelvin, found["kelvin"])
            elif not content.raw:
                wanted = wanted | found["offset"]
            if "color_mix" in changes:
                changes["color_mix"] = wanted.get("color_mix", {}) | changes["color_mix"]
            changes = wanted | changes
            if found["skipped"]:
                ed.notes.append(f"the preset also uses what Imago lacks: {', '.join(found['skipped'])}")
        if "color_mix" in changes:
            changes["color_mix"] = current.model_dump()["color_mix"] | changes["color_mix"]
        if changes.get("lut"):
            changes["lut"] = ed.keep_lut(changes["lut"], current.lut)
        if self.kelvin:
            if not (content.raw and content.raw.kelvin):
                raise ImagoError("kelvin needs a RAW photo that records its light; use temperature or neutral_point")
            balance = develop.kelvin_settings(content.raw.kelvin, self.kelvin)
        elif self.neutral_point:
            to_photo = np.linalg.inv(geo.mat(layer.matrix))
            x, y = geo.project(to_photo, np.array([self.neutral_point], float))[0]
            if not (0 <= x < content.width and 0 <= y < content.height):
                raise ImagoError("neutral_point is outside the photo")
            balance = develop.neutral_at(ed.project.light(content), int(x), int(y))
            if balance is None:
                raise ImagoError("that spot is black or clipped, so its color says nothing; pick a mid gray")
        automatic = develop.auto_settings(ed.project.light(content), content) if self.auto else {}
        balanced = dict(zip(("temperature", "tint"), balance, strict=True)) if balance else {}
        content.develop = m.Develop.model_validate(current.model_dump() | automatic | balanced | changes)


class Clear(m.Strict):
    """Make a photo clear: take out motion blur, soft focus and grain with a neural network on this computer.
    Takes several minutes. Works on the RAW data, so all develop settings still apply. Very long smears stay."""

    op: Literal["clear"]
    layer: LayerRef | None = Field(None, description="default: the bottom photo")
    amount: float = Field(100, ge=0, le=100, description="0 removes it; changing only this is quick")
    size: int | None = Field(
        None,
        ge=512,
        description="long side in px it works at, normally the whole photo; around 2000 is several times faster and"
        " undoes longer smears, but leaves the photo soft at full size",
    )

    def run(self, ed: Editor) -> None:
        content = _photo_layer(ed, self.layer).content
        if self.amount == 0:
            content.clear = None
            return
        done = content.clear
        size = min(self.size or (done.size if done else m.MAX_SIDE), max(content.width, content.height))
        change = done.change if done and done.size == size else ed.project.find_blur(content, size)
        content.clear = m.Clearing(change=change, size=size, amount=self.amount)


class FixLens(m.Strict):
    """Undo what the lens did: bent lines, and dark corners and colored edges where the lens database has
    measured them. Finds the profile from the camera facts in the photo."""

    op: Literal["lens"]
    layer: LayerRef | None = Field(None, description="default: the bottom photo")
    profile: bool = Field(True, description="use the measured profile of this camera and lens")
    vignetting: bool = True
    distortion: float = Field(0, ge=-100, le=100, description="bend by hand; positive cures bulging lines")
    remove: bool = Field(False, description="take all lens corrections off again")

    def run(self, ed: Editor) -> None:
        content = _photo_layer(ed, self.layer).content
        if self.remove:
            content.lens = None
            return
        fix = m.LensFix(profile=self.profile, vignetting=self.vignetting, distortion=self.distortion)
        if self.profile:
            facts = content.raw.model_dump() if content.raw else raw.kept_facts(content.exif)
            found = lens.find(facts.get("camera") or "", facts.get("lens") or "")
            if found and facts.get("focal_length"):
                fix.camera, fix.lens = facts["camera"], facts["lens"]
                fix.focal_length, fix.aperture = facts["focal_length"], facts.get("aperture") or 8.0
                ed.notes.append(f"lens profile: {found[0]}")
            elif self.distortion:
                fix.profile = False
            else:
                raise ImagoError(
                    f"no lens profile for camera '{facts.get('camera') or 'unknown'}' and lens"
                    f" '{facts.get('lens') or 'unknown'}'; give distortion to straighten lines by hand"
                )
        content.lens = fix


class DevelopLocal(m.Strict):
    """Develop only the selected part of a photo, on top of its overall settings. Pass id to change the
    settings of an existing local adjustment instead. It stays attached to the photo when the photo moves."""

    op: Literal["develop_local"]
    layer: LayerRef | None = Field(None, description="default: the bottom photo")
    settings: m.LocalSettings
    name: str = "local"
    id: str | None = None

    def run(self, ed: Editor) -> None:
        layer = _photo_layer(ed, self.layer)
        if self.id:
            found = next((x for x in layer.content.local if x.id == self.id), None)
            if found is None:
                ids = [x.id for x in layer.content.local]
                raise ImagoError(f"no local adjustment '{self.id}' on {layer.id}; it has {ids}")
            changes = self.settings.model_dump(exclude_unset=True)
            found.settings = m.LocalSettings.model_validate(found.settings.model_dump() | changes)
            return
        mask = ed.need_selection()
        size = layer.content.width, layer.content.height
        # Kept in the photo's own coordinates, so no later transform has to touch it.
        attached = ed.warp_mask(ed.project.put(mask), np.linalg.inv(geo.mat(layer.matrix)), size, 0)
        if ed.project.asset(attached).getbbox() is None:
            raise ImagoError("the selection does not touch the photo")
        layer.content.local.append(
            m.LocalAdjustment(id=ed.new_id("A"), name=self.name, mask=attached, settings=self.settings)
        )


class RemoveLocal(m.Strict):
    """Remove one local adjustment from a photo, or all of them."""

    op: Literal["remove_local"]
    layer: LayerRef | None = Field(None, description="default: the bottom photo")
    id: str | None = Field(None, description="omit to remove all")

    def run(self, ed: Editor) -> None:
        content = _photo_layer(ed, self.layer).content
        if self.id and self.id not in [x.id for x in content.local]:
            raise ImagoError(f"no local adjustment '{self.id}'; there is {[x.id for x in content.local]}")
        content.local = [x for x in content.local if self.id and x.id != self.id]


# --- Masks -----------------------------------------------------------------------------------


class MaskFromSelection(m.Strict):
    """Show only the selected part of a layer (keep) or hide it (hide). Combines with an existing mask."""

    op: Literal["mask"]
    layer: LayerRef
    mode: Literal["keep", "hide"] = "keep"
    replace: bool = Field(False, description="discard the existing mask instead of combining")

    def run(self, ed: Editor) -> None:
        layer, mask = ed.layer(self.layer), ed.need_selection()
        if self.mode == "hide":
            mask = ImageOps.invert(mask)
        if layer.mask and not self.replace:
            mask = ImageChops.multiply(ed.project.asset(layer.mask), mask)
        layer.mask = ed.project.put(mask)


class MaskBrush(m.Strict):
    """Hide or reveal parts of a layer with brush strokes. This is the eraser."""

    op: Literal["mask_brush"]
    layer: LayerRef
    mode: Literal["hide", "reveal"] = "hide"
    strokes: list[Annotated[list[m.Point], Field(min_length=1)]] = Field(min_length=1)
    size: float = Field(40, ge=1, le=4000)
    hardness: float = Field(80, ge=0, le=100)

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        mask = ed.project.asset(layer.mask) if layer.mask else Image.new("L", ed.size, 255)
        stroke = select.brush(ed.size, self.strokes, self.size, self.hardness)
        if self.mode == "hide":
            mask = ImageChops.multiply(mask, ImageOps.invert(stroke))
        else:
            mask = ImageChops.lighter(mask, stroke)
        layer.mask = ed.project.put(mask)


class RemoveMask(m.Strict):
    """Remove a layer's mask, showing all of it again."""

    op: Literal["remove_mask"]
    layer: LayerRef

    def run(self, ed: Editor) -> None:
        ed.layer(self.layer).mask = None


# --- Selections ------------------------------------------------------------------------------


class Selecting(m.Strict):
    mode: Literal["replace", "add", "subtract", "intersect"] = Field(
        "replace", description="how to combine with the current selection"
    )
    feather: float = Field(0, ge=0, le=500, description="soften the edge by this many px")


class SelectShape(Selecting):
    """Select a rect or ellipse (x, y, width, height) or a polygon (points)."""

    op: Literal["select_shape"]
    shape: Literal["rect", "ellipse", "polygon"] = "rect"
    x: float = 0
    y: float = 0
    width: Size | None = None
    height: Size | None = None
    points: list[m.Point] | None = Field(None, min_length=3)

    @model_validator(mode="after")
    def _complete(self):
        if self.shape == "polygon" and not self.points:
            raise ValueError("polygon needs points")
        if self.shape != "polygon" and not (self.width and self.height):
            raise ValueError(f"{self.shape} needs width and height")
        return self

    def run(self, ed: Editor) -> None:
        data = self.points if self.shape == "polygon" else (self.x, self.y, self.width, self.height)
        ed.set_selection(select.draw(ed.size, self.shape, data), self.mode, self.feather)


class SelectColor(Selecting):
    """Select by color, like a magic wand. Give a point to pick up its color, or a color.
    With contiguous (needs a point) only the connected area is selected."""

    op: Literal["select_color"]
    point: m.Point | None = None
    color: m.Color | None = None
    tolerance: m.Byte = Field(30, description="largest difference allowed in any channel")
    contiguous: bool = True
    layer: LayerRef | None = Field(None, description="look at this layer alone instead of the visible result")

    @model_validator(mode="after")
    def _complete(self):
        if not self.point and not self.color:
            raise ValueError("give a point or a color")
        if self.contiguous and not self.point:
            raise ValueError("contiguous needs a point; pass contiguous=false to match a color everywhere")
        return self

    def run(self, ed: Editor) -> None:
        seed = None
        if self.point:
            seed = (math.floor(self.point[0]), math.floor(self.point[1]))
            if not (0 <= seed[0] < ed.state.width and 0 <= seed[1] < ed.state.height):
                raise ImagoError(f"point {self.point} is outside the {ed.state.width}x{ed.state.height} canvas")
        color = m.rgba(self.color)[:3] if self.color else None
        found = select.by_color(ed.composite(self.layer), seed, color, self.tolerance, self.contiguous)
        ed.set_selection(found, self.mode, self.feather)


class SelectTones(Selecting):
    """Select by brightness, such as only the highlights or only the shadows."""

    op: Literal["select_tones"]
    low: m.Byte = 0
    high: m.Byte = 255
    softness: float = Field(20, ge=0, le=128, description="how gradually the selection fades outside the range")

    @model_validator(mode="after")
    def _ordered(self):
        if self.low >= self.high:
            raise ValueError("low must be below high")
        return self

    def run(self, ed: Editor) -> None:
        found = select.by_tone(ed.composite(), self.low, self.high, self.softness)
        ed.set_selection(found, self.mode, self.feather)


class SelectGradient(Selecting):
    """Select with a straight fade: full at `start` and beyond it, nothing from `end` on. Good for skies."""

    op: Literal["select_gradient"]
    start: m.Point
    end: m.Point

    def run(self, ed: Editor) -> None:
        if self.start == self.end:
            raise ImagoError("start and end must differ")
        ed.set_selection(select.fade(ed.size, self.start, self.end), self.mode, self.feather)


class SelectObject(Selecting):
    """Select the object inside a box, following its outline. Draw the box a little larger than the object.
    If the result is wrong, repeat with include points on missed parts and exclude points on extras."""

    op: Literal["select_object"]
    x: float
    y: float
    width: Size
    height: Size
    include: list[m.Point] = []
    exclude: list[m.Point] = []
    fill_holes: bool = Field(False, description="keep gaps enclosed by the object, such as reflections")
    layer: LayerRef | None = Field(None, description="look at this layer alone instead of the visible result")

    def run(self, ed: Editor) -> None:
        box = (self.x, self.y, self.width, self.height)
        found = select.by_object(ed.composite(self.layer), box, self.include, self.exclude, self.fill_holes)
        ed.set_selection(found, self.mode, self.feather)


class SelectSubject(Selecting):
    """Select the main subject, found by a neural network, with soft edges around hair and fur. Invert the
    selection with modify_selection to work on the background."""

    op: Literal["select_subject"]
    layer: LayerRef | None = Field(None, description="look at this layer alone instead of the visible result")

    def run(self, ed: Editor) -> None:
        ed.set_selection(vision.subject(ed.composite(self.layer)), self.mode, self.feather)


class SelectBrush(Selecting):
    """Select by painting over an area, such as a wire or a face."""

    op: Literal["select_brush"]
    strokes: list[Annotated[list[m.Point], Field(min_length=1)]] = Field(min_length=1)
    size: float = Field(40, ge=1, le=4000)
    hardness: float = Field(80, ge=0, le=100)

    def run(self, ed: Editor) -> None:
        ed.set_selection(select.brush(ed.size, self.strokes, self.size, self.hardness), self.mode, self.feather)


class SelectLayer(Selecting):
    """Select the visible shape of a layer."""

    op: Literal["select_layer"]
    layer: LayerRef

    def run(self, ed: Editor) -> None:
        layer = ed.layer(self.layer)
        if isinstance(layer.content, m.AdjustmentContent):
            mask = ed.project.asset(layer.mask) if layer.mask else Image.new("L", ed.size, 255)
        else:
            mask = ed.project.renderer.layer_pixels(layer, *ed.size).getchannel("A")
        ed.set_selection(mask, self.mode, self.feather)


class ModifySelection(m.Strict):
    """Change the current selection. Steps run in this order: grow, feather, invert."""

    op: Literal["modify_selection"]
    grow: int = Field(0, ge=-500, le=500, description="px; negative shrinks")
    feather: float = Field(0, ge=0, le=500)
    invert: bool = False

    def run(self, ed: Editor) -> None:
        mask = ed.need_selection()
        if self.grow:
            mask = select.grow(mask, self.grow)
        if self.feather:
            mask = mask.filter(ImageFilter.GaussianBlur(self.feather))
        ed.set_selection(ImageOps.invert(mask) if self.invert else mask)


class Deselect(m.Strict):
    """Clear the selection, so later ops apply everywhere."""

    op: Literal["deselect"]

    def run(self, ed: Editor) -> None:
        ed.state.selection = None


# --- Canvas ----------------------------------------------------------------------------------


class Crop(m.Strict):
    """Crop the canvas, to a box or to proportions such as 4:5. Layers keep their pixels outside the crop."""

    op: Literal["crop"]
    x: int | None = None
    y: int | None = None
    width: m.Side | None = None
    height: m.Side | None = None
    aspect: str | None = Field(
        None, pattern=r"^\d+(\.\d+)?:\d+(\.\d+)?$",
        description="width:height; takes the largest such box, so leave x, y, width and height out",
    )  # fmt: skip
    focus: m.Point | None = Field(
        None, description="with aspect: keep this point near the middle; default is the selection, or the center"
    )

    @model_validator(mode="after")
    def _one_way(self):
        box = (self.x, self.y, self.width, self.height)
        if (self.aspect and any(v is not None for v in box)) or (not self.aspect and any(v is None for v in box)):
            raise ValueError("give either x, y, width and height, or aspect")
        return self

    def run(self, ed: Editor) -> None:
        w, h = ed.size
        x, y, cw, ch = self.x, self.y, self.width, self.height
        if self.aspect:
            a, b = (float(v) for v in self.aspect.split(":"))
            if not (a and b):
                raise ImagoError("aspect needs two numbers above zero")
            cw, ch = min(w, max(1, round(h * a / b))), min(h, max(1, round(w * b / a)))
            selected = ed.selection()
            if self.focus:
                fx, fy = self.focus
            elif selected:
                x0, y0, x1, y1 = selected.point(lambda v: 255 if v > 127 else 0).getbbox() or (0, 0, w, h)
                fx, fy = (x0 + x1) / 2, (y0 + y1) / 2
            else:
                fx, fy = w / 2, h / 2
            x = min(max(round(fx - cw / 2), 0), w - cw)
            y = min(max(round(fy - ch / 2), 0), h - ch)
        if x < 0 or y < 0 or x + cw > w or y + ch > h:
            raise ImagoError(f"the crop leaves the {w}x{h} canvas; use resize_canvas to add space")
        ed.warp_canvas(geo.translate(-x, -y), cw, ch)


class ResizeCanvas(m.Strict):
    """Change the canvas size without scaling what is on it. New space is transparent."""

    op: Literal["resize_canvas"]
    width: m.Side
    height: m.Side
    anchor: m.Anchor = "center"

    def run(self, ed: Editor) -> None:
        fx, fy = anchor_factors(self.anchor)
        dx, dy = round((self.width - ed.state.width) * fx), round((self.height - ed.state.height) * fy)
        ed.warp_canvas(geo.translate(dx, dy), self.width, self.height)


class ResizeImage(m.Strict):
    """Scale the canvas and everything on it. One side alone keeps proportions."""

    op: Literal["resize_image"]
    width: m.Side | None = None
    height: m.Side | None = None

    def run(self, ed: Editor) -> None:
        w, h = ed.size
        if not (self.width or self.height):
            raise ImagoError("give a width or a height")
        nw = self.width or max(1, round(w * self.height / h))
        nh = self.height or max(1, round(h * self.width / w))
        ed.warp_canvas(geo.scale(nw / w, nh / h), nw, nh, math.sqrt(nw / w * nh / h))


class RotateCanvas(m.Strict):
    """Turn or mirror the whole image."""

    op: Literal["rotate_canvas"]
    degrees: Literal[0, 90, 180, 270] = Field(0, description="clockwise")
    flip: Literal["horizontal", "vertical"] | None = None

    def run(self, ed: Editor) -> None:
        w, h = ed.size
        nw, nh = (h, w) if self.degrees in (90, 270) else (w, h)
        turn = np.round(geo.rotate(self.degrees))
        mirror = {None: (1, 1), "horizontal": (-1, 1), "vertical": (1, -1)}[self.flip]
        matrix = geo.translate(nw / 2, nh / 2) @ geo.scale(*mirror) @ turn @ geo.translate(-w / 2, -h / 2)
        ed.warp_canvas(matrix, nw, nh)
        for layer in ed.state.layers:
            if isinstance(layer.content, m.Fill) and layer.content.gradient:
                g = layer.content.gradient
                angle = math.radians(g.angle + self.degrees)
                g.angle = math.degrees(math.atan2(math.sin(angle) * mirror[1], math.cos(angle) * mirror[0]))


class Straighten(m.Strict):
    """Rotate the image a little and crop away the empty corners, keeping its proportions. Without degrees,
    it levels the picture by the straight lines in it."""

    op: Literal["straighten"]
    degrees: float | None = Field(None, ge=-45, le=45, description="clockwise; omit to find it")

    def run(self, ed: Editor) -> None:
        w, h = ed.size
        degrees = self.degrees
        if degrees is None:
            degrees = upright.tilt(ed.composite())
            ed.notes.append(f"straightened by {degrees} degrees; check the horizon")
        angle = math.radians(abs(degrees))
        k = 1 / (math.cos(angle) + math.sin(angle) * max(w / h, h / w))
        nw, nh = max(1, math.floor(w * k)), max(1, math.floor(h * k))
        matrix = geo.translate(nw / 2, nh / 2) @ geo.rotate(degrees) @ geo.translate(-w / 2, -h / 2)
        ed.warp_canvas(matrix, nw, nh)


class Upright(m.Strict):
    """Make leaning buildings and trees stand up straight, as when the camera was tilted up, then crop away
    the empty edges. Goes by the upright lines in the picture, so check the result."""

    op: Literal["upright"]
    amount: float = Field(100, gt=0, le=100, description="how far to go; 70 to 90 often looks more natural")

    def run(self, ed: Editor) -> None:
        matrix, width, height = upright.upright(ed.composite(), self.amount)
        ed.warp_canvas(matrix, width, height)


Op = Annotated[
    AddImage | AddText | AddShape | AddFill | AddAdjustment | Paint | Heal | Remove | Clone
    | SetLayer | UpdateContent | Transform | Reorder | Duplicate | Delete | Merge
    | SetEffects | AddFilter | RemoveFilter
    | DevelopPhoto | Clear | FixLens | DevelopLocal | RemoveLocal
    | MaskFromSelection | MaskBrush | RemoveMask
    | SelectSubject | SelectBrush | SelectShape | SelectColor | SelectTones | SelectGradient | SelectObject
    | SelectLayer | ModifySelection | Deselect
    | Crop | ResizeCanvas | ResizeImage | RotateCanvas | Straighten | Upright,
    Field(discriminator="op"),
]  # fmt: skip
OPS = TypeAdapter(list[Op])


def parse_ops(data: Any) -> list[Op]:
    try:
        return OPS.validate_python(data)
    except ValidationError as e:
        raise ImagoError(f"invalid ops: {explain(e)}") from None


def run_ops(editor: Editor, ops: list[Op]) -> None:
    for i, op in enumerate(ops):
        try:
            op.run(editor)
            editor.revalidate()
        except ImagoError as e:
            raise ImagoError(f"op {i} ({op.op}) failed, so none of the batch was applied: {e}") from None
        except ValidationError as e:
            raise ImagoError(f"op {i} ({op.op}) failed, so none of the batch was applied: {explain(e)}") from None

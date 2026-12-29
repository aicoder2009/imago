"""Let an agent see and measure the canvas."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import model as m
from .errors import ImagoError
from .render import layer_bounds
from .store import Project

Region = tuple[int, int, int, int]


def clip_region(region: list[int] | None, w: int, h: int) -> Region:
    """[x, y, width, height] -> a box inside the canvas."""
    if region is None:
        return 0, 0, w, h
    if len(region) != 4:
        raise ImagoError("region is [x, y, width, height]")
    x, y, rw, rh = region
    box = max(0, x), max(0, y), min(w, x + rw), min(h, y + rh)
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ImagoError(f"region {region} does not touch the {w}x{h} canvas")
    return box


def on_checkerboard(image: Image.Image, cell: int = 8) -> Image.Image:
    if image.getchannel("A").getextrema()[0] == 255:
        return image.convert("RGB")
    yy, xx = np.indices((image.height, image.width)) // cell
    board = np.where((xx + yy) % 2, 205, 245).astype(np.uint8)
    base = Image.fromarray(board).convert("RGBA")
    return Image.alpha_composite(base, image).convert("RGB")


def fit_to(image: Image.Image, longest: int, zoom: bool = False) -> Image.Image:
    k = longest / max(image.size)
    if k >= 1:
        k = min(math.floor(k), 16) if zoom else 1
    if k == 1:
        return image
    size = max(1, round(image.width * k)), max(1, round(image.height * k))
    if k > 1:
        return image.resize(size, Image.Resampling.NEAREST)
    if image.mode == "RGBA":
        return image.convert("RGBa").resize(size, Image.Resampling.LANCZOS).convert("RGBA")
    return image.resize(size, Image.Resampling.LANCZOS)


def draw_grid(picture: Image.Image, box: Region) -> int:
    """Overlay lines labeled in canvas coordinates. Returns their spacing."""
    x0, y0, x1, y1 = box
    k = picture.width / (x1 - x0)
    raw = max(x1 - x0, y1 - y0) / 10
    unit = 10 ** math.floor(math.log10(max(raw, 1)))
    step = next(unit * f for f in (1, 2, 5, 10) if unit * f >= raw)
    draw = ImageDraw.Draw(picture, "RGBA")
    font = ImageFont.load_default(max(10, picture.width // 80))

    def label(x: float, y: float, value: int) -> None:
        b = draw.textbbox((x + 2, y + 1), str(value), font=font)
        draw.rectangle([b[0] - 2, b[1] - 1, b[2] + 2, b[3] + 1], fill=(0, 0, 0, 190))
        draw.text((x + 2, y + 1), str(value), font=font, fill=(255, 255, 255, 255))

    xs, ys = range(-(-x0 // step) * step, x1, step), range(-(-y0 // step) * step, y1, step)
    for x in xs:
        px = (x - x0) * k
        draw.line([px, 0, px, picture.height], fill=(255, 0, 200, 130))
    for y in ys:
        py = (y - y0) * k
        draw.line([0, py, picture.width, py], fill=(255, 0, 200, 130))
    for x in xs:
        label((x - x0) * k, 0, x)
    for y in ys:
        label(0, (y - y0) * k, y)
    return step


def tint_selection(image: Image.Image, mask: Image.Image) -> Image.Image:
    """Dim what is not selected in red and outline the edge, as in a quick mask."""
    rgb = on_checkerboard(image)
    red = Image.blend(rgb, Image.new("RGB", rgb.size, (255, 0, 60)), 0.6)
    out = Image.composite(rgb, red, mask)
    hard = mask.point(lambda v: 255 if v > 127 else 0)
    n = max(3, 2 * round(max(image.size) / 1200) + 1)
    edge = ImageChops.subtract(hard.filter(ImageFilter.MaxFilter(n)), hard)
    out.paste((0, 255, 255), mask=edge)
    return out


def difference(before: Image.Image, after: Image.Image) -> dict:
    """What changed between two composites."""
    if before.size != after.size:
        return {"canvas": f"{before.width}x{before.height} -> {after.width}x{after.height}"}
    changed = _changed(before, after)
    share = float((changed > 0).mean() * 100)
    if share == 0:
        return {"changed_percent": 0}
    x0, y0, x1, y1 = Image.fromarray(changed).getbbox()
    return {"changed_percent": round(share, 2) or 0.01, "changed_region": [x0, y0, x1 - x0, y1 - y0]}


def _changed(a: Image.Image, b: Image.Image) -> np.ndarray:
    diff = ImageChops.difference(a.convert("RGBa"), b.convert("RGBa"))
    return np.frombuffer(diff.tobytes(), np.uint8).reshape(a.height, a.width, 4).max(-1)


def heatmap(before: Image.Image, after: Image.Image) -> Image.Image:
    if before.size != after.size:
        raise ImagoError("the canvas size changed, so there is no difference map; use compare='side_by_side'")
    gray = np.asarray(on_checkerboard(after).convert("L"), np.float32) * 0.35
    heat = np.minimum(_changed(before, after).astype(np.float32) * 4, 255)
    hot = np.where(heat > 0, np.maximum(heat, 90), 0)
    rgb = np.stack([np.maximum(gray, hot), gray + hot * 0.3, gray], -1)
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))


def side_by_side(before: Image.Image, after: Image.Image) -> Image.Image:
    a, b = on_checkerboard(before), on_checkerboard(after)
    h = max(a.height, b.height)
    gap = max(4, (a.width + b.width) // 150)
    out = Image.new(
        "RGB", (a.width + gap + b.width, h), (128, 128, 128)
    )  # A color here would tint how the photos look.
    out.paste(a, (0, 0))
    out.paste(b, (a.width + gap, 0))
    return out


def contact_sheet(pictures: list[tuple[str, Image.Image | None]], cell: int = 300) -> Image.Image:
    """Labeled thumbnails in rows of four."""
    columns = min(4, len(pictures))
    rows = -(-len(pictures) // columns)
    font = ImageFont.load_default(14)
    row_h = round(cell * 0.75) + 24
    sheet = Image.new("RGB", (columns * cell, rows * row_h), (32, 32, 32))
    draw = ImageDraw.Draw(sheet)
    for i, (label, picture) in enumerate(pictures):
        x, y = i % columns * cell, i // columns * row_h
        if picture:
            thumb = picture.copy()
            thumb.thumbnail((cell - 8, row_h - 28), Image.Resampling.LANCZOS)
            sheet.paste(on_checkerboard(thumb.convert("RGBA")), (x + (cell - thumb.width) // 2, y + 4))
        else:
            draw.text((x + 8, y + row_h // 2), "cannot be read", font=font, fill=(255, 120, 120))
        while font.getlength(label) > cell - 12 and len(label) > 4:
            label = label[:-4] + "..."
        draw.text((x + 6, y + row_h - 20), label, font=font, fill=(235, 235, 235))
    return sheet


# --- Describing ------------------------------------------------------------------------------


def _round(values) -> list[int]:
    return [round(v) for v in values]


def describe_layer(layer: m.Layer, asset) -> dict:
    out: dict = {"id": layer.id, "name": layer.name, "kind": layer.content.kind}
    box = layer_bounds(layer, asset)
    if box:
        out["bounds"] = _round((box[0], box[1], box[2] - box[0], box[3] - box[1]))
    content = layer.content.model_dump(exclude={"kind"}, exclude_defaults=True)
    content.pop("asset", None)
    if isinstance(layer.content, m.Raster):
        c = layer.content
        content = {"original_size": [c.width, c.height]}
        if c.raw:
            content["raw"] = c.raw.model_dump(exclude_none=True, exclude={"baseline", "color"})
        if c.clear:
            content["clear"] = {"amount": c.clear.amount, "size": c.clear.size}
        if c.lens:
            content["lens"] = c.lens.model_dump(exclude_defaults=True) | {"profile": c.lens.profile}
        if changed := c.develop.model_dump(exclude_defaults=True):
            changed.get("lut", {}).pop("file", None)  # An internal name, which would only confuse.
            content["develop"] = changed
        if c.local:
            content["local"] = [
                {"id": x.id, "name": x.name, **x.settings.model_dump(exclude_defaults=True)} for x in c.local
            ]
    out["content"] = content
    for key, default in (("visible", True), ("opacity", 100), ("blend", "normal"), ("clip", False)):
        if (value := getattr(layer, key)) != default:
            out[key] = value
    if layer.mask:
        out["masked"] = True
    if layer.filters:
        out["filters"] = [
            {"id": f.id, **f.filter.model_dump(), **({"masked": True} if f.mask else {})} for f in layer.filters
        ]
    for key in ("shadow", "outline"):
        if effect := getattr(layer, key):
            out[key] = effect.model_dump()
    return out


def describe_selection(project: Project, state: m.State) -> dict | None:
    if not state.selection:
        return None
    mask = project.asset(state.selection)
    x0, y0, x1, y1 = mask.point(lambda v: 255 if v > 127 else 0).getbbox() or mask.getbbox()
    share = float(np.asarray(mask, np.float32).mean() / 2.55)
    return {"bounds": [x0, y0, x1 - x0, y1 - y0], "percent_of_canvas": round(share, 2)}


def describe(project: Project, state: m.State | None = None) -> dict:
    state = state or project.state
    return {
        "canvas": [state.width, state.height],
        "step": project.current["step"],
        "layers_top_to_bottom": [describe_layer(x, project.asset) for x in reversed(state.layers)],
        "selection": describe_selection(project, state),
    }


# --- Measuring -------------------------------------------------------------------------------


def _hex(rgb) -> str:
    return "#" + "".join(f"{round(float(v)):02x}" for v in rgb)


def _luminance(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float32) / 255
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return linear @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def sample_points(image: Image.Image, points: list[list[int]]) -> list[dict]:
    out = []
    for p in points:
        if len(p) != 2 or not (0 <= p[0] < image.width and 0 <= p[1] < image.height):
            raise ImagoError(f"point {p} is outside the {image.width}x{image.height} canvas")
        *rgb, a = image.getpixel((int(p[0]), int(p[1])))
        out.append({"point": p, "color": _hex(rgb), **({"alpha": a} if a < 255 else {})})
    return out


def region_stats(image: Image.Image, box: Region) -> dict:
    arr = np.asarray(image.crop(box))
    seen = arr[arr[..., 3] > 0]
    out = {"region": [box[0], box[1], box[2] - box[0], box[3] - box[1]]}
    if not len(seen):
        return out | {"empty": True}
    rgb = seen[:, :3]
    tone = rgb @ np.array([0.299, 0.587, 0.114])
    low, mid, high = np.percentile(tone, [1, 50, 99])
    spread = rgb.max(-1).astype(int) - rgb.min(-1)
    counts, _ = np.histogram(tone, 16, (0, 256))
    return out | {
        "average_color": _hex(rgb.mean(0)),
        "brightness": {"p1": round(low), "median": round(mid), "p99": round(high)},
        "crushed_shadows_percent": round(float((rgb.max(-1) <= 2).mean() * 100), 2),
        "blown_highlights_percent": round(float((rgb.min(-1) >= 253).mean() * 100), 2),
        "average_channel_spread": round(float(spread.mean()), 1),
        "histogram_16_bins_percent": [round(float(c / len(rgb) * 100), 1) for c in counts],
        "transparent_percent": round(float((arr[..., 3] == 0).mean() * 100), 2),
    }


def text_contrast(project: Project, state: m.State, layer: m.Layer) -> dict:
    """WCAG contrast between a text layer and what is right behind its letters."""
    if not isinstance(layer.content, m.Text):
        raise ImagoError(f"{layer.id} is not a text layer")
    index = next(i for i, x in enumerate(state.layers) if x.id == layer.id)
    shape = project.renderer.layer_pixels(layer, state.width, state.height).getchannel("A")
    ink = np.asarray(shape) > 200
    if not ink.any():
        raise ImagoError("no part of the text is visible on the canvas")
    below = state.model_copy(update={"layers": state.layers[:index]})
    behind = np.asarray(on_checkerboard(project.render(below)))
    front = np.asarray(on_checkerboard(project.render(state)))
    if layer.outline:  # The outline is what the letters stand against.
        behind = np.full_like(behind, m.rgba(layer.outline.color)[:3])
    a, b = _luminance(front[ink]), _luminance(behind[ink])
    ratio = (np.maximum(a, b) + 0.05) / (np.minimum(a, b) + 0.05)
    worst, typical = np.percentile(ratio, [5, 50])
    large = layer.content.size >= 24
    return {
        "layer": layer.id,
        "contrast_typical": round(float(typical), 2),
        "contrast_worst": round(float(worst), 2),
        "needed_for_wcag_aa": 3.0 if large else 4.5,
    }

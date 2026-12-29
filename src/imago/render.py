"""Turn a document state into pixels."""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import develop, pixels
from . import geometry as geo
from . import model as m
from .text import draw_text


def _with_alpha(color: str, mask: Image.Image) -> Image.Image:
    r, g, b, a = m.rgba(color)
    out = Image.new("RGBA", mask.size, (r, g, b, 0))
    out.putalpha(mask if a == 255 else mask.point(lambda v: round(v * a / 255)))
    return out


def _draw_shape(s: m.Shape, scale: float) -> tuple[Image.Image, np.ndarray]:
    pad = 1.0
    if s.shape in ("line", "polygon"):
        pad += s.stroke_width * (3 if s.arrow else 1)
    w, h = s.width + 2 * pad, s.height + 2 * pad
    area = w * h * scale * scale
    oversample = 4 if area < 2e6 else 2 if area < 1.2e7 else 1
    k = scale * oversample
    k = min(k, math.sqrt(1.2e8 / (w * h)))
    size = (max(1, math.ceil(w * k)), max(1, math.ceil(h * k)))

    def blank():
        image = Image.new("L", size, 0)
        return image, ImageDraw.Draw(image)

    def box(inset: float):
        edge = (pad + inset) * k
        return [edge, edge, (pad + s.width - inset) * k - 1, (pad + s.height - inset) * k - 1]

    def solid(inset: float) -> Image.Image:
        image, draw = blank()
        b = box(inset)
        if b[2] < b[0] or b[3] < b[1]:
            return image
        if s.shape == "ellipse":
            draw.ellipse(b, fill=255)
        else:
            limit = min(b[2] - b[0], b[3] - b[1]) / 2
            draw.rounded_rectangle(b, min(max(0, s.radius - inset) * k, limit), fill=255)
        return image

    pts = [((x + pad) * k, (y + pad) * k) for x, y in s.points]
    fill = stroke = None
    if s.shape in ("rect", "ellipse"):
        fill = solid(0) if s.fill else None
        if s.stroke and s.stroke_width:
            stroke = ImageChops.subtract(solid(0), solid(s.stroke_width))
    else:
        if s.fill and s.shape == "polygon":
            fill, draw = blank()
            draw.polygon(pts, fill=255)
        if s.stroke and s.stroke_width:
            stroke, draw = blank()
            path = pts + pts[:2] if s.shape == "polygon" else list(pts)
            r = s.stroke_width * k / 2
            head = None
            if s.arrow and s.shape == "line":
                (ax, ay), (bx, by) = path[-2], path[-1]
                length = math.hypot(bx - ax, by - ay) or 1
                ux, uy = (bx - ax) / length, (by - ay) / length
                reach = min(r * 7, length)
                neck = (bx - ux * reach, by - uy * reach)
                half = reach * 0.45
                head = [
                    (bx, by),
                    (neck[0] - uy * half, neck[1] + ux * half),
                    (neck[0] + uy * half, neck[1] - ux * half),
                ]
                path[-1] = neck
            draw.line(path, fill=255, width=max(1, round(2 * r)), joint="curve")
            for x, y in path if head is None else path[:-1]:
                draw.ellipse([x - r, y - r, x + r, y + r], fill=255)
            if head:
                draw.polygon(head, fill=255)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    for color, mask in ((s.fill, fill), (s.stroke, stroke)):
        if mask is not None:
            part = _with_alpha(color, mask)
            out = part if out.getbbox() is None else Image.alpha_composite(out, part)
    return out, geo.translate(-pad, -pad) @ geo.scale(w / size[0], h / size[1])


def _gradient(g: m.Gradient, w: int, h: int) -> Image.Image:
    x = (np.arange(w, dtype=np.float32) + 0.5 - w / 2)[None, :]
    y = (np.arange(h, dtype=np.float32) + 0.5 - h / 2)[:, None]
    if g.type == "radial":
        t = np.sqrt((x / (w / 2)) ** 2 + (y / (h / 2)) ** 2) / math.sqrt(2)
    else:
        c, s = math.cos(math.radians(g.angle)), math.sin(math.radians(g.angle))
        t = (x * c + y * s) / (abs(w * c) + abs(h * s)) + 0.5
    stops = sorted(g.stops, key=lambda s: s.at)
    at = [s.at for s in stops]
    colors = np.array([m.rgba(s.color) for s in stops], float)
    table = np.stack([np.interp(np.linspace(0, 1, 4096), at, colors[:, c]) for c in range(4)], -1)
    index = np.clip(np.broadcast_to(t, (h, w)) * 4095, 0, 4095).astype(np.int32)
    return Image.fromarray(np.round(table).astype(np.uint8)[index])


def _place(image: Image.Image, matrix: np.ndarray, size: tuple[int, int]) -> Image.Image:
    """Draw an image onto an empty canvas through a matrix that maps its pixels to the canvas."""
    w, h = size
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    a = matrix / matrix[2, 2]
    span = max(image.size)
    flat = abs(a[2, 0]) * span < 1e-6 and abs(a[2, 1]) * span < 1e-6
    if flat and abs(a[0, 0]) * span < 1e-3 and abs(a[1, 1]) * span < 1e-3:
        image = image.transpose(Image.Transpose.TRANSPOSE)
        a = a[:, [1, 0, 2]]
    if flat and abs(a[0, 1]) * span < 1e-3 and abs(a[1, 0]) * span < 1e-3:
        # Upright: resample only the visible part, with a filter that is right for shrinking too.
        if a[0, 0] < 0:
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            a = a @ geo.translate(image.width, 0) @ geo.scale(-1, 1)
        if a[1, 1] < 0:
            image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            a = a @ geo.translate(0, image.height) @ geo.scale(1, -1)
        sx, sy, tx, ty = a[0, 0], a[1, 1], a[0, 2], a[1, 2]
        left, top = round(tx), round(ty)
        right = max(left + 1, round(tx + image.width * sx))
        bottom = max(top + 1, round(ty + image.height * sy))
        x0, y0, x1, y1 = max(0, left), max(0, top), min(w, right), min(h, bottom)
        if x0 >= x1 or y0 >= y1:
            return out
        kx, ky = image.width / (right - left), image.height / (bottom - top)
        src = ((x0 - left) * kx, (y0 - top) * ky, (x1 - left) * kx, (y1 - top) * ky)
        if kx == 1 and ky == 1:
            part = image.crop(tuple(round(v) for v in src))
        else:
            part = image.convert("RGBa").resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS, box=src).convert("RGBA")
        out.paste(part, (x0, y0))
        return out
    # Rotated or in perspective: shrink first so detail does not alias, then warp with a clear border.
    k = geo.mean_scale(a, (0, 0, *image.size))
    image = image.convert("RGBa")
    if k < 0.75:
        small = (max(1, round(image.width * k)), max(1, round(image.height * k)))
        a = a @ geo.scale(image.width / small[0], image.height / small[1])
        image = image.resize(small, Image.Resampling.HAMMING)  # No ringing at hard edges.
    arr = cv2.copyMakeBorder(np.asarray(image), 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
    # OpenCV puts pixel centers on whole numbers; everything else here puts pixel edges there.
    a = geo.translate(-0.5, -0.5) @ a @ geo.translate(-1.5, -1.5)
    warped = cv2.warpPerspective(arr, a, size, flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))
    return Image.frombytes("RGBa", size, warped.tobytes()).convert("RGBA")


def local_box(content: m.Content) -> geo.Box | None:
    """A layer's extent in its own coordinates, or None when it covers the whole canvas."""
    match content:
        case m.Raster():
            return (0, 0, content.width, content.height)
        case m.Shape():
            return (0, 0, max(content.width, 1e-3), max(content.height, 1e-3))
        case m.Text():
            image, x, y = draw_text(content, 1)
            return (x + 2, y + 2, x + image.width - 2, y + image.height - 2)
    return None


def layer_outline(layer: m.Layer, asset) -> np.ndarray | None:
    """Four canvas points around what a layer shows. For a masked layer that is what the mask lets through."""
    box = local_box(layer.content)
    points = geo.project(geo.mat(layer.matrix), geo.corners(box)) if box else None
    if layer.mask:
        seen = asset(layer.mask).point(lambda v: 255 if v > 127 else 0).getbbox()
        if seen and points is None:
            return geo.corners(seen)
        if seen:
            low, high = np.maximum(points.min(0), seen[:2]), np.minimum(points.max(0), seen[2:])
            if (high > low).all():
                return geo.corners((*low, *high))
    return points


def layer_bounds(layer: m.Layer, asset) -> geo.Box | None:
    """The upright box around layer_outline."""
    p = layer_outline(layer, asset)
    return None if p is None else (*p.min(0).tolist(), *p.max(0).tolist())


class Renderer:
    """Renders states whose assets live in one project. Finished composites are cached."""

    def __init__(self, asset, light, lut):
        self.lut = lut
        self.asset = asset  # Loads stored pixels or a mask by name.
        self.light = light  # Loads a photo as linear light.
        self._photos: OrderedDict[str, Image.Image] = OrderedDict()
        self._cache: OrderedDict[str, Image.Image] = OrderedDict()

    def photo(self, content: m.Raster) -> Image.Image:
        """A raster layer's picture with its develop settings applied."""
        if content.untouched:
            return self.asset(content.asset).convert("RGBA")
        key = content.model_dump_json()
        if key not in self._photos:
            rgb = develop.develop(self.light(content), content, self.asset, self.lut)
            image = Image.fromarray(np.rint(rgb * 255).astype(np.uint8)).convert("RGBA")
            if content.raw is None:
                image.putalpha(self.asset(content.asset).convert("RGBA").getchannel("A"))
            self._photos[key] = image
            while len(self._photos) > 3:
                self._photos.popitem(last=False)
        self._photos.move_to_end(key)
        return self._photos[key]

    def layer_pixels(self, layer: m.Layer, w: int, h: int) -> Image.Image:
        """One layer's own pixels on the canvas: content, filters and mask, without blend or opacity."""
        c = layer.content
        matrix = geo.mat(layer.matrix)
        match c:
            case m.Raster():
                image = _place(self.photo(c), matrix, (w, h))
            case m.Shape():
                k = min(max(geo.mean_scale(matrix, local_box(c)), 0.05), 50)
                drawn, to_local = _draw_shape(c, k)
                image = _place(drawn, matrix @ to_local, (w, h))
            case m.Text():
                k = min(max(geo.mean_scale(matrix, (0, 0, c.size, c.size)), 0.02), 50)
                drawn, x, y = draw_text(c, k)
                image = _place(drawn, matrix @ geo.scale(1 / k, 1 / k) @ geo.translate(x, y), (w, h))
            case m.Fill():
                image = Image.new("RGBA", (w, h), m.rgba(c.color)) if c.color else _gradient(c.gradient, w, h)
            case _:
                raise ValueError(c)
        for f in layer.filters:
            done = pixels.apply_filter(image, f.filter)
            if f.mask:
                mask = self.asset(f.mask)
                done = Image.composite(done.convert("RGBa"), image.convert("RGBa"), mask).convert("RGBA")
            image = done
        if layer.mask:
            image.putalpha(ImageChops.multiply(image.getchannel("A"), self.asset(layer.mask)))
        return image

    def composite(self, state: m.State) -> Image.Image:
        key = hashlib.sha1(state.model_dump_json(exclude={"selection", "next_id"}).encode()).hexdigest()
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        w, h = state.width, state.height
        if (single := lone_photo(state)) is not None:
            return self._keep(key, self.layer_pixels(single, w, h))
        rgb = np.zeros((h, w, 3), np.float32)
        alpha = np.zeros((h, w, 1), np.float32)
        for base, clipped in clip_groups(state.layers):
            if not base.visible:
                continue
            strength = base.opacity / 100
            if isinstance(base.content, m.AdjustmentContent):
                self._adjust(rgb, base, None)
                continue
            image = self.layer_pixels(base, w, h)
            for under in self._effects(base, image):
                _over(rgb, alpha, under, "normal", strength)
            if any(c.visible for c in clipped):
                image = self._clip(image, clipped)
            _over(rgb, alpha, image, base.blend, strength)
        out = np.concatenate([rgb, alpha], -1)
        result = Image.fromarray(np.round(np.clip(out, 0, 1) * 255).astype(np.uint8))
        return self._keep(key, result)

    def _keep(self, key: str, image: Image.Image) -> Image.Image:
        self._cache[key] = image
        while len(self._cache) > 4:
            self._cache.popitem(last=False)
        return image

    def _clip(self, image: Image.Image, clipped: list[m.Layer]) -> Image.Image:
        """Paint layers into the base layer's shape. The base's alpha never changes."""
        w, h = image.size
        shape = image.getchannel("A")
        rgb = np.asarray(image.convert("RGB"), np.float32) / 255
        full = np.ones((h, w, 1), np.float32)
        for layer in clipped:
            if not layer.visible:
                continue
            if isinstance(layer.content, m.AdjustmentContent):
                self._adjust(rgb, layer, shape)
            else:
                pixels_ = self.layer_pixels(layer, w, h)
                for under in self._effects(layer, pixels_):
                    _over(rgb, full, under, "normal", layer.opacity / 100)
                _over(rgb, full, pixels_, layer.blend, layer.opacity / 100)
        out = Image.fromarray(np.round(np.clip(rgb, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
        out.putalpha(shape)
        return out

    def _adjust(self, rgb: np.ndarray, layer: m.Layer, within: Image.Image | None) -> None:
        mask = self.asset(layer.mask) if layer.mask else None
        box = (mask or within).getbbox() if (mask or within) else (0, 0, rgb.shape[1], rgb.shape[0])
        if box is None:
            return
        area = np.s_[box[1] : box[3], box[0] : box[2]]
        before = rgb[area]
        after = pixels.blend(layer.blend, before, pixels.adjust(before, layer.content.adjustment))
        amount = layer.opacity / 100
        if mask:
            amount = np.asarray(mask.crop(box), np.float32)[..., None] / 255 * amount
        rgb[area] = before + (after - before) * amount

    @staticmethod
    def _effects(layer: m.Layer, image: Image.Image) -> list[Image.Image]:
        """What sits beneath the layer: shadow first, then outline."""
        out, shape = [], image.getchannel("A")
        if layer.outline:
            r = layer.outline.width
            n = math.ceil(r)
            yy, xx = np.mgrid[-n : n + 1, -n : n + 1]
            disk = (xx**2 + yy**2 <= (r + 0.25) ** 2).astype(np.uint8)
            grown = Image.fromarray(cv2.dilate(np.asarray(shape), disk)).filter(ImageFilter.GaussianBlur(0.5))
            shape = ImageChops.lighter(grown, shape)
            out.append(_with_alpha(layer.outline.color, shape))
        if layer.shadow:
            s = layer.shadow
            moved = Image.new("L", shape.size, 0)
            moved.paste(shape, (round(s.dx), round(s.dy)))
            out.insert(0, _with_alpha(s.color, moved.filter(ImageFilter.GaussianBlur(s.blur / 2))))
        return out


def _over(rgb: np.ndarray, alpha: np.ndarray, image: Image.Image, mode: str, opacity: float) -> None:
    """Composite an RGBA image onto the backdrop in place (W3C compositing formula)."""
    box = image.getchannel("A").getbbox()
    if box is None or opacity == 0:
        return
    area = np.s_[box[1] : box[3], box[0] : box[2]]
    src = np.asarray(image.crop(box), np.float32) / 255
    cs, a_s = src[..., :3], src[..., 3:] * opacity
    cb, ab = rgb[area], alpha[area]
    ao = a_s + ab * (1 - a_s)
    mixed = cs if mode == "normal" else (1 - ab) * cs + ab * pixels.blend(mode, cb, cs)
    co = (a_s * mixed + (1 - a_s) * ab * cb) / np.maximum(ao, 1e-6)
    rgb[area] = np.where(ao > 0, co, 0)
    alpha[area] = ao


def lone_photo(state: m.State) -> m.Layer | None:
    """The only visible layer, if it is a picture that needs no compositing."""
    seen = [x for x in state.layers if x.visible]
    if len(seen) != 1 or not isinstance(seen[0].content, m.Raster):
        return None
    x = seen[0]
    return x if x.opacity == 100 and not (x.shadow or x.outline) else None


def clip_groups(layers: list[m.Layer]) -> list[tuple[m.Layer, list[m.Layer]]]:
    """Pair every ordinary layer with the clipped layers that sit directly above it."""
    groups: list[tuple[m.Layer, list[m.Layer]]] = []
    for layer in layers:
        if layer.clip and groups and not isinstance(groups[-1][0].content, m.AdjustmentContent):
            groups[-1][1].append(layer)
        else:
            groups.append((layer, []))
    return groups

"""Read and write layered Photoshop files."""

from __future__ import annotations

import os
from pathlib import Path
from typing import get_args

from PIL import Image

from . import model as m
from .errors import ImagoError
from .render import clip_groups

MODES = {"add": "LINEAR_DODGE"}
ADJUSTMENTS = {
    "brightnesscontrast", "levels", "curves", "exposure", "vibrance", "huesaturation", "colorbalance",
    "blackandwhite", "photofilter", "channelmixer", "colorlookup", "invert", "posterize", "threshold",
    "selectivecolor", "gradientmap",
}  # fmt: skip


def save(project, state: m.State, target: Path) -> dict:
    """Pixel layers with their names, order, opacity, blending, masks and clipping.

    Text, shapes and fills become pixels, and develop settings and filters are applied to them.
    Adjustment layers have no equal here, so what lies under one is merged into a single layer.
    """
    try:
        from psd_tools import PSDImage
        from psd_tools.constants import BlendMode
    except ImportError:
        raise ImagoError("PSD export needs psd-tools") from None
    w, h = state.width, state.height
    groups = clip_groups(state.layers)
    merged_until = 0
    for i, (base, clipped) in enumerate(groups):
        if any(isinstance(x.content, m.AdjustmentContent) and x.visible for x in (base, *clipped)):
            merged_until = i + 1
    # In an RGB document psd-tools turns each layer's transparency into a mask; with RGBA it stays transparency.
    document = PSDImage.new("RGBA", (w, h))
    notes = []

    def add(image: Image.Image, name: str, layer: m.Layer | None = None, clipping: bool = False) -> None:
        box = image.getchannel("A").getbbox()
        if box is None:
            return
        out = document.create_pixel_layer(image.crop(box), name=name, top=box[1], left=box[0])
        if layer:
            out.opacity = round(layer.opacity * 2.55)
            out.blend_mode = getattr(BlendMode, MODES.get(layer.blend, layer.blend.upper()))
            out.visible = layer.visible
            if layer.mask:
                out.create_mask(project.asset(layer.mask), top=0, left=0)
        out.clipping = clipping

    if merged_until:
        under = [x for base, clipped in groups[:merged_until] for x in (base, *clipped)]
        add(project.render(state.model_copy(update={"layers": under})), "merged adjustments")
        notes.append("adjustment layers and what lies under them were merged into one layer")
    renderer = project.renderer
    for base, clipped in groups[merged_until:]:
        for i, layer in enumerate((base, *clipped)):
            # The mask stays editable, so the pixels are drawn without it.
            image = renderer.layer_pixels(layer.model_copy(update={"mask": None}), w, h)
            if layer.shadow or layer.outline:
                under = renderer._effects(layer, image)
                for k, effect in enumerate(under):
                    add(effect, f"{layer.name} effect {k + 1}", clipping=i > 0)
            add(image, layer.name, layer, clipping=i > 0)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    document.save(temp)
    os.replace(temp, target)
    out = {"path": str(target), "size": [w, h], "bytes": target.stat().st_size, "layers": len(document)}
    return out | ({"warnings": notes} if notes else {})


def load(path: Path) -> tuple[tuple[int, int], list[dict], list[str]]:
    """The layers of a Photoshop file, bottom to top, with the canvas size and what could not be kept.

    Each layer is its pixels trimmed to size, where they sit, and how it blends. Groups are opened up and
    their opacity and visibility passed down. Text, shapes and smart objects arrive as pixels.
    """
    try:
        from psd_tools import PSDImage
        from psd_tools.constants import BlendMode
    except ImportError:
        raise ImagoError("opening PSD layers needs psd-tools") from None
    try:
        document = PSDImage.open(path)
        size = document.size
    except (OSError, ValueError, AssertionError) as e:
        raise ImagoError(f"cannot read '{path.name}' as a Photoshop file: {e}") from None
    w, h = size
    if w * h > m.MAX_PIXELS or max(size) > m.MAX_SIDE:
        raise ImagoError(f"'{path.name}' is {w}x{h}, over the {m.MAX_PIXELS // 10**6} MP limit")
    blends = {getattr(BlendMode, MODES.get(x, x.upper())): x for x in get_args(m.Blend)}
    layers: list[dict] = []
    notes: dict[str, None] = {}

    def walk(group, opacity: float, visible: bool) -> None:
        for layer in group:
            shown = visible and layer.visible
            strength = opacity * layer.opacity / 255
            if layer.is_group():
                if layer.blend_mode not in (BlendMode.PASS_THROUGH, BlendMode.NORMAL) or layer.has_mask():
                    notes[f"group '{layer.name}' lost its blend mode or mask"] = None
                walk(layer, strength, shown)
                continue
            if layer.kind in ADJUSTMENTS:
                notes[f"adjustment layer '{layer.name}' ({layer.kind}) was left out"] = None
                continue
            if layer.has_effects():
                notes[f"layer effects on '{layer.name}' were left out"] = None
            # A layer's own pixels, or for text, fills and shapes a drawing of them.
            image = layer.topil() if layer.has_pixels() else layer.composite(apply_mask=False)
            left, top = layer.left, layer.top
            if image is None:
                notes[f"layer '{layer.name}' has nothing Imago can read"] = None
                continue
            if image.width * image.height > m.MAX_PIXELS or max(image.size) > m.MAX_SIDE:
                raise ImagoError(f"layer '{layer.name}' is over the size limit")
            blend = blends.get(layer.blend_mode)
            if blend is None:
                notes[f"layer '{layer.name}' had a blend mode Imago lacks, now normal"] = None
            mask = None
            if layer.has_mask() and not layer.mask.disabled and (drawn := layer.mask.topil()):
                mask = Image.new("L", size, layer.mask.background_color)
                mask.paste(drawn.convert("L"), (layer.mask.left, layer.mask.top))
            layers.append(
                {
                    "name": layer.name,
                    "image": image.convert("RGBA"),
                    "left": left,
                    "top": top,
                    "opacity": round(strength / 2.55, 1),
                    "blend": blend or "normal",
                    "visible": shown,
                    "clip": bool(layer.clipping),
                    "mask": mask,
                }
            )

    walk(document, 255.0, True)
    return size, layers, list(notes)

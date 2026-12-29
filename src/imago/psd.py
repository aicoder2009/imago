"""Write a project as a layered Photoshop file."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image

from . import model as m
from .errors import ImagoError
from .render import clip_groups

MODES = {"add": "LINEAR_DODGE"}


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

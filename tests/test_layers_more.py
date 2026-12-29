"""Blend modes, adjustments and filters that came later, and Photoshop files."""

from typing import get_args

import numpy as np
import pytest
from PIL import Image

from imago import model as m
from imago import pixels


@pytest.mark.parametrize("mode", get_args(m.Blend))
def test_every_blend_mode_stays_in_range(mode):
    rng = np.random.default_rng(0)
    a, b = (rng.random((8, 8, 3), np.float32) for _ in range(2))
    out = pixels.blend(mode, a, b)
    assert out.shape == a.shape and out.min() >= -1e-5 and out.max() <= 1 + 1e-5


def test_new_adjustments_and_filters(doc):
    for adjustment in (
        {"type": "color_balance", "midtones": [60, 0, -60]},
        {"type": "channel_mixer", "monochrome": True, "red": [40, 40, 20]},
        {"type": "gradient_map", "colors": ["#102040", "#ffd9a0"]},
        {"type": "photo_filter", "density": 60},
    ):
        report, _ = doc({"op": "add_adjustment", "adjustment": adjustment}, dry_run=True)
        assert report["changed_percent"] > 5, adjustment["type"]
    for f in ({"type": "motion_blur", "length": 15, "angle": 30}, {"type": "median"}, {"type": "high_pass"}):
        report, _ = doc({"op": "add_filter", "layer": "L1", "filter": f}, dry_run=True)
        assert report["changed_percent"] > 0, f["type"]


def test_psd_keeps_layers_and_looks_the_same(app, doc, tmp_path):
    psd_tools = pytest.importorskip("psd_tools")
    doc(
        {"op": "add_shape", "shape": "rect", "x": 10, "y": 10, "width": 50, "height": 40, "fill": "blue", "name": "box",
         "opacity": 50, "blend": "multiply"},
        {"op": "add_text", "text": "hi", "x": 120, "y": 20, "color": "white", "name": "title"},
    )  # fmt: skip
    info = app.export("p.imago", "out.psd")
    assert info["layers"] == 3
    saved = psd_tools.PSDImage.open(tmp_path / "out.psd")
    assert [x.name for x in saved] == ["photo", "box", "title"]
    assert saved[1].opacity in (127, 128) and saved[1].blend_mode.name == "MULTIPLY"
    assert not any(x.has_mask() for x in saved) and len(Image.open(tmp_path / "out.psd").layers) == 3
    app.export("p.imago", "flat.png")
    doc({"op": "select_shape", "x": 0, "y": 0, "width": 30, "height": 60}, {"op": "mask", "layer": "box"})
    app.export("p.imago", "masked.psd")
    masked = psd_tools.PSDImage.open(tmp_path / "masked.psd")
    assert [x.has_mask() for x in masked] == [False, True, False]
    app.export("p.imago", "flat.png", overwrite=True)
    saved = masked
    flat = np.asarray(Image.open(tmp_path / "flat.png").convert("RGB"), int)
    again = np.asarray(saved.composite().convert("RGB"), int)
    assert np.abs(flat - again).mean() < 1.5

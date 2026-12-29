"""Lens corrections."""

import numpy as np
import pytest

from imago import lens
from imago import model as m

T100 = "Canon EOS Rebel T100"
KIT = "EF-S18-55mm f/3.5-5.6 III"


def lines():
    """A grid of thin white lines on black."""
    out = np.zeros((600, 900, 3), np.float32)
    out[::100] = out[:, ::100] = 1
    return out


def test_profile_of_a_kit_lens_bends_lines_back():
    pytest.importorskip("lensfunpy")
    assert lens.find(T100, KIT)[0].startswith("Canon EF-S 18-55mm")
    assert lens.find(T100, "a lens nobody made") is None
    fix = m.LensFix(camera=T100, lens=KIT, focal_length=18, aperture=8)
    out = lens.correct(lines(), fix)
    assert out.shape == (600, 900, 3) and out.min() >= 0
    assert np.abs(out - lines()).mean() > 0.01


@pytest.mark.parametrize("amount", [60, -60])
def test_bending_by_hand_fills_the_frame(amount):
    flat = np.full((300, 500, 3), 0.5, np.float32)
    out = lens.correct(flat, m.LensFix(profile=False, distortion=amount))
    assert np.allclose(out, 0.5, atol=0.01)


def test_lens_op_without_camera_facts_needs_a_hand_amount(app, doc):
    with pytest.raises(Exception, match="no lens profile"):
        doc({"op": "lens"})
    report, _ = doc({"op": "lens", "distortion": 50})
    assert report["changed_percent"] > 0
    doc({"op": "lens", "remove": True})
    assert app.inspect("p.imago")["layers_top_to_bottom"][0]["content"] == {"original_size": [200, 120]}

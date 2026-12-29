"""Subject selection and object removal, with stand-ins for the networks."""

import numpy as np
import pytest

from imago import nets
from imago.errors import ImagoError


@pytest.fixture
def fake(monkeypatch):
    def net(name):
        if name == "subject":
            return lambda x: np.where(x[:, :1] - x[:, 1:2] > 1, 9.0, -9.0)  # "The subject" is what is red.
        return lambda image, mask: image * (1 - mask) * 255 + mask * 90  # Holes come back gray.

    monkeypatch.setattr(nets, "net", net)


def test_subject_and_removal(fake, doc):
    report, _ = doc({"op": "select_subject"})
    x, y, w, h = report["selection"]["bounds"]
    assert abs(x - 70) <= 2 and abs(y - 30) <= 2 and abs(w - 60) <= 4 and abs(h - 60) <= 4
    report, out = doc({"op": "remove"}, {"op": "deselect"})
    r, g, b, _ = out.getpixel((100, 60))
    assert abs(r - 90) <= 2 and r == g == b
    assert out.getpixel((10, 10))[0] == 62  # The rest is untouched.


def test_removing_most_of_the_picture_is_refused(fake, doc):
    with pytest.raises(ImagoError):
        doc({"op": "select_shape", "x": 0, "y": 0, "width": 200, "height": 100}, {"op": "remove"})


def test_brush_selection(doc):
    report, _ = doc({"op": "select_brush", "strokes": [[[20, 20], [80, 20]]], "size": 10, "hardness": 100})
    x, y, w, h = report["selection"]["bounds"]
    assert 14 <= x <= 16 and 14 <= y <= 16 and 9 <= h <= 12

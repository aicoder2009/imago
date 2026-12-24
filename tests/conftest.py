import numpy as np
import pytest
from PIL import Image

from imago.api import Imago


@pytest.fixture
def photo(tmp_path):
    """A gray gradient with a red disc at (100, 60), radius 30."""
    yy, xx = np.mgrid[0:120, 0:200]
    arr = np.stack([60 + xx // 4] * 3, -1).astype(np.uint8)
    arr[(xx - 100) ** 2 + (yy - 60) ** 2 <= 900] = (210, 30, 30)
    path = tmp_path / "photo.png"
    Image.fromarray(arr).save(path)
    return path


@pytest.fixture
def app(tmp_path):
    return Imago([tmp_path])


@pytest.fixture
def doc(app, photo):
    """An app with the photo open. Call it with ops; it returns (report, composite)."""
    app.create("p.imago", "photo.png", None, None, None)
    return lambda *ops, **kw: app.edit("p.imago", list(ops), **kw)


@pytest.fixture
def blank(app):
    app.create("b.imago", None, 100, 100, "white")
    return lambda *ops, **kw: app.edit("b.imago", list(ops), **kw)

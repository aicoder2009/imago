"""LUTs, clearing up photos, and what exports remember."""

import numpy as np
import pytest
from PIL import Image

from imago import clear, lut
from imago.errors import ImagoError


def write_cube(path, look, n=9, header=""):
    axis = np.linspace(0, 1, n)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    rows = look(np.stack([r, g, b], -1).reshape(-1, 3))
    lines = "\n".join(" ".join(f"{v:.6f}" for v in row) for row in rows)
    path.write_text(f'# made by a test\nTITLE "x"\n{header}LUT_3D_SIZE {n}\n\n{lines}\n')
    return path


@pytest.fixture
def swap(tmp_path):
    """A LUT that trades red for blue."""
    return write_cube(tmp_path / "swap.cube", lambda c: c[:, ::-1])


def test_cube_matches_a_lattice_walk(tmp_path):
    rng = np.random.default_rng(1)
    noise = rng.random((9**3, 3))
    table = lut.read(write_cube(tmp_path / "n.cube", lambda c: noise))
    colors = rng.random((40, 1, 3), np.float32)
    got = lut.apply(colors, table, 1)
    for color, out in zip(colors[:, 0], got[:, 0], strict=True):
        spot = color.astype(float) * 8
        corner = np.minimum(spot.astype(int), 7)
        part, value = spot - corner, table.values[tuple(corner)].astype(float)
        for axis in np.argsort(-part):
            before = table.values[tuple(corner)].astype(float)
            corner[axis] += 1
            value += (table.values[tuple(corner)] - before) * part[axis]
        assert out == pytest.approx(value, abs=1e-5)


def test_other_lut_files(tmp_path):
    curve = tmp_path / "c.cube"
    curve.write_text("LUT_1D_SIZE 3\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 2 2 2\n0 0 0\n1 1 0.5\n1 1 1\n")
    assert lut.apply(np.float32([[[0.5, 1, 1]]]), lut.read(curve), 1)[0, 0] == pytest.approx([0.5, 1, 0.5])
    axis = np.arange(16) * 17
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    Image.fromarray(np.stack([r, g, b], -1).reshape(64, 64, 3).astype(np.uint8)).save(tmp_path / "hald.png")
    colors = np.random.default_rng(2).random((5, 5, 3), np.float32)
    assert lut.apply(colors, lut.read(tmp_path / "hald.png"), 1) == pytest.approx(colors, abs=1e-5)


def test_lut_strength_removal_and_warning(doc, swap, tmp_path):
    def disc(*ops):
        return doc(*ops)[1].getpixel((100, 60))[:3]

    assert disc({"op": "develop", "settings": {"lut": {"file": "swap.cube"}}}) == (30, 30, 210)
    swap.unlink()  # The project keeps its own copy.
    assert disc({"op": "develop", "settings": {"lut": {"amount": 50}}}) == (120, 30, 120)
    assert disc({"op": "develop", "settings": {"lut": None}}) == (210, 30, 30)
    with pytest.raises(ImagoError, match="no LUT yet"):
        doc({"op": "develop", "settings": {"lut": {"amount": 50}}})
    write_cube(tmp_path / "log.cube", lambda c: np.clip((c - 0.2) * 2, 0, 1))
    report, _ = doc({"op": "develop", "settings": {"lut": {"file": "log.cube"}}})
    assert "log video" in report["warnings"][0]


def test_bad_luts_are_explained(doc, tmp_path):
    (tmp_path / "short.cube").write_text("LUT_3D_SIZE 4\n0 0 0\n")
    for name, reason in (("short.cube", "64 colors"), ("photo.png", "Hald"), ("none.cube", "no LUT at")):
        with pytest.raises(ImagoError, match=reason):
            doc({"op": "develop", "settings": {"lut": {"file": name}}})


def test_batch_copies_a_lut(app, doc, swap, tmp_path):
    doc({"op": "develop", "settings": {"lut": {"file": "swap.cube"}}})
    swap.unlink()
    app.batch(["photo.png"], "out", look_from="p.imago", format="png")
    assert Image.open(tmp_path / "out/photo.png").getpixel((100, 60)) == (30, 30, 210)


def test_try_luts(app, doc, swap):
    info, sheet = app.try_luts("p.imago", ["*.cube"])
    assert len(info["luts"]) == 1 and sheet.width > 700


@pytest.fixture
def network(monkeypatch):
    """Stands in for the model: adds a fine checkerboard, and a cast that must not come through."""
    runs = []

    def run(tile):
        runs.append(tile.shape)
        checks = np.indices(tile.shape[:2]).sum(0)[..., None] % 2 * 0.1 - 0.05
        return (tile + checks + 0.2).astype(np.float32)

    monkeypatch.setattr(clear, "_network", lambda: run)
    return runs


def test_clear_adds_detail_and_stays_adjustable(doc, network):
    before = np.asarray(doc({"op": "deselect"})[1], int)[..., :3]
    after = np.asarray(doc({"op": "clear"})[1], int)[..., :3]
    change = after - before
    assert np.abs(change).mean() > 8
    assert abs(change.mean()) < 1.5  # No cast.
    half = np.asarray(doc({"op": "clear", "amount": 50})[1], int)[..., :3] - before
    assert np.abs(half).mean() == pytest.approx(np.abs(change).mean() / 2, rel=0.15)
    assert len(network) == 1  # A new amount does not run the network again.
    gone = np.asarray(doc({"op": "clear", "amount": 0})[1], int)[..., :3]
    assert (gone == before).all()


def test_tiles_cover_and_blend(network):
    picture = np.full((700, 1100, 3), 0.4, np.float32)
    out = clear._restore(picture)
    assert out.shape == picture.shape and len(network) == 6
    assert abs(out.mean() - 0.6) < 1e-3
    assert set(network) == {(512, 512, 3)}


def test_exports_keep_when_but_not_where(app, tmp_path):
    exif = Image.Exif()
    exif[0x0110], exif[0x0132], exif[0x0112] = "Camera X", "2026:01:02 03:04:05", 6
    exif.get_ifd(0x8769)[0x9003] = "2026:01:02 03:04:05"
    exif.get_ifd(0x8825)[1] = "N"
    Image.new("RGB", (40, 20), "gray").save(tmp_path / "tagged.jpg", exif=exif)
    app.create("t.imago", "tagged.jpg", None, None, None)
    app.export("t.imago", "o.jpg")
    kept = Image.open(tmp_path / "o.jpg").getexif()
    assert kept[0x0110] == "Camera X" and kept.get_ifd(0x8769)[0x9003] == "2026:01:02 03:04:05"
    assert 0x0112 not in kept and not kept.get_ifd(0x8825)
    assert Image.open(tmp_path / "o.jpg").size == (20, 40)


def test_enhanced_enlargement_is_seamless_and_true_to_the_picture(app, photo, tmp_path):
    app.create("e.imago", "photo.png", None, None, None)
    done = app.export("e.imago", "big.png", width=700, enhance=True)
    assert done["size"] == [700, 420]
    big = Image.open(tmp_path / "big.png")
    plain = np.asarray(Image.open(photo).resize((700, 420), Image.Resampling.LANCZOS), int)
    assert np.abs(np.asarray(big, int) - plain).mean() < 3
    columns = np.asarray(big.convert("L"), int)[:60].mean(0)  # Tiles meet at 512, where the photo is a smooth ramp.
    assert abs(columns[512] - columns[511]) < 2.5
    with pytest.raises(ImagoError, match="larger than the canvas"):
        app.export("e.imago", "small.png", width=100, enhance=True)

from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from dng import write_dng
from PIL import Image

from imago import develop, raw
from imago import model as m
from imago.errors import ImagoError


@pytest.fixture
def scene():
    """Gray steps from dark to brighter than green can record, with a colored patch."""
    light = np.zeros((120, 240, 3))
    for i, level in enumerate((0.02, 0.08, 0.18, 0.4, 0.8, 1.3)):
        light[:, i * 40 : (i + 1) * 40] = level
    light[80:, :80] = (0.3, 0.1, 0.05)
    return light


@pytest.fixture
def shot(app, tmp_path, scene):
    """An app with a RAW photo open. Call it with ops; it returns the new composite."""
    write_dng(tmp_path / "shot.dng", scene)
    app.create("r.imago", "shot.dng", None, None, None)
    return lambda *ops: app.edit("r.imago", list(ops))[1]


def gray(image, step):
    return image.getpixel((step * 40 + 20, 40))[:3]


def test_raw_opens_balanced_and_in_order(app, shot):
    image = app.project("r.imago").render()
    assert image.size == (240, 120)
    steps = [gray(image, i) for i in range(5)]
    assert all(max(s) - min(s) <= 3 for s in steps)
    assert [s[1] for s in steps] == sorted({s[1] for s in steps})
    r, g, b = image.getpixel((40, 105))[:3]
    assert r > g > b
    facts = app.inspect("r.imago")["layers_top_to_bottom"][0]["content"]["raw"]
    assert facts["camera"] == "Imago Test" and 6200 <= facts["kelvin"] <= 6800


def test_raw_orientation_is_applied(app, tmp_path, scene):
    write_dng(tmp_path / "turned.dng", scene, orientation=6)
    assert app.create("t.imago", "turned.dng", None, None, None)["canvas"] == [120, 240]
    assert app.browse(".")[0]["showing"][0]["size"] == [120, 240]


def test_highlights_come_back_from_raw_but_not_from_jpeg(app, shot, tmp_path):
    bright = shot({"op": "develop", "settings": {"exposure": 1.0}})
    bright.convert("RGB").save(tmp_path / "bright.png")
    before = gray(bright, 4)[1] - gray(bright, 3)[1]
    recovered = shot({"op": "develop", "settings": {"exposure": 0, "highlights": -60}})
    after = gray(recovered, 4)[1] - gray(recovered, 3)[1]
    assert after > before
    assert gray(recovered, 4)[1] < 245


def test_kelvin_direction_and_limits(shot, doc):
    r, _, b = gray(shot({"op": "develop", "kelvin": 9000}), 2)
    assert r > b + 8
    r, _, b = gray(shot({"op": "develop", "kelvin": 4000}), 2)
    assert b > r + 8
    with pytest.raises(ImagoError, match="needs a RAW photo"):
        doc({"op": "develop", "kelvin": 5000})


def test_neutral_point_removes_a_cast(app, tmp_path):
    Image.new("RGB", (60, 60), (150, 120, 90)).save(tmp_path / "cast.png")
    app.create("c.imago", "cast.png", None, None, None)
    _, image = app.edit("c.imago", [{"op": "develop", "neutral_point": [30, 30]}])
    r, g, b, _ = image.getpixel((30, 30))
    assert max(r, g, b) - min(r, g, b) <= 2


def test_developing_a_png_and_resetting_is_lossless(app, doc, photo):
    _, changed = doc({"op": "develop", "settings": {"exposure": 1, "clarity": 30}})
    assert changed.getpixel((10, 10))[0] > 62
    _, back = doc({"op": "develop", "reset": True})
    assert np.array_equal(np.asarray(back)[..., :3], np.asarray(Image.open(photo)))


def test_near_neutral_develop_barely_changes_a_png(doc, photo):
    _, image = doc({"op": "develop", "settings": {"exposure": 0.001}})
    difference = np.asarray(image, int)[..., :3] - np.asarray(Image.open(photo), int)
    assert np.abs(difference).max() <= 1


def test_transparency_survives_developing(app, tmp_path):
    Image.new("RGBA", (20, 20), (100, 100, 100, 77)).save(tmp_path / "glass.png")
    app.create("a.imago", "glass.png", None, None, None)
    _, image = app.edit("a.imago", [{"op": "develop", "settings": {"exposure": 1}}])
    assert image.getpixel((5, 5))[3] == 77


@pytest.mark.parametrize(
    "setting, spot, brighter",
    [
        ({"shadows": 60}, 0, True),
        ({"highlights": -60}, 4, False),
        ({"whites": 40}, 3, True),
        ({"blacks": -60}, 0, False),
        ({"vignette": -80}, 0, False),
        ({"curve": [[0, 0], [128, 170], [255, 255]]}, 2, True),
    ],
)
def test_tone_settings_push_the_right_way(app, shot, setting, spot, brighter):
    before = gray(app.project("r.imago").render(), spot)[1]
    after = gray(shot({"op": "develop", "settings": setting}), spot)[1]
    assert after > before if brighter else after < before


def test_color_mix_leaves_other_colors_alone(doc):
    _, image = doc({"op": "develop", "settings": {"color_mix": {"red": {"saturation": -100}}}})
    r, g, b, _ = image.getpixel((100, 60))
    assert max(r, g, b) - min(r, g, b) <= 2
    assert image.getpixel((10, 10))[:3] == (62, 62, 62)


def test_local_adjustment_follows_the_photo_and_adds_to_global(app, doc):
    select = {"op": "select_shape", "x": 0, "y": 0, "width": 50, "height": 120}
    local = {"op": "develop_local", "name": "left", "settings": {"exposure": 1}}
    _, image = doc(select, local, {"op": "deselect"})
    assert image.getpixel((20, 10))[0] > 85 and image.getpixel((60, 10))[0] == 75
    _, image = doc({"op": "rotate_canvas", "flip": "horizontal"})
    assert image.getpixel((179, 10))[0] > 85 and image.getpixel((139, 10))[0] == 75
    _, image = doc({"op": "develop", "settings": {"exposure": -1}}, {"op": "rotate_canvas", "flip": "horizontal"})
    assert abs(image.getpixel((20, 10))[0] - 65) <= 1  # Minus one stop overall, plus one here.
    layer = app.inspect("p.imago")["layers_top_to_bottom"][0]
    _, image = doc({"op": "remove_local", "id": layer["content"]["local"][0]["id"]})
    assert image.getpixel((20, 10))[0] < 60


def test_bands_match_developing_in_one_piece():
    rng = np.random.default_rng(1)
    linear = cv2.resize(rng.random((30, 40, 3), np.float32), (2000, 1500), interpolation=cv2.INTER_CUBIC)
    linear = np.clip(linear, 0.001, 1.5)
    s = m.Develop(shadows=60, highlights=-60, clarity=60, dehaze=30, texture=40, color_noise=30, noise_reduction=30)
    whole = develop._render(linear, s, m.Shot(baseline=0.5), (2000, 1500, 0, 0))
    banded = develop._render_area(linear, s, m.Shot(baseline=0.5), (0, 0, 2000, 1500))
    assert np.abs(whole - banded).max() < 2 / 255


def test_16_bit_export_keeps_more_than_256_levels(app, tmp_path):
    ramp = np.linspace(0.05, 0.5, 1200)[None, :, None] * np.ones((40, 1, 3))
    write_dng(tmp_path / "ramp.dng", ramp)
    app.create("g.imago", "ramp.dng", None, None, None)
    report = app.export("g.imago", "ramp.tif", bits=16)
    pixels = cv2.imread(str(tmp_path / "ramp.tif"), cv2.IMREAD_UNCHANGED)
    assert report["bits"] == 16 and pixels.dtype == np.uint16
    assert len(np.unique(pixels[20, :, 1])) > 600
    app.edit("g.imago", [{"op": "add_text", "text": "Hi", "x": 5, "y": 5}])
    with pytest.raises(ImagoError, match="one developed"):
        app.export("g.imago", "ramp2.tif", bits=16)


def test_select_tones_and_gradient(doc):
    report, _ = doc({"op": "select_gradient", "start": [0, 0], "end": [100, 0]})
    assert abs(report["selection"]["percent_of_canvas"] - 25) < 2
    report, _ = doc({"op": "select_tones", "low": 60, "high": 80, "softness": 0})
    x, _, w, _ = report["selection"]["bounds"]
    assert x == 0 and 82 <= w <= 86


def test_straighten_leaves_no_empty_corners(doc):
    _, image = doc({"op": "straighten", "degrees": 5})
    assert image.getchannel("A").getextrema()[0] == 255
    assert abs(image.width / image.height - 200 / 120) < 0.02


def test_browse_and_batch(app, shot, tmp_path, photo):
    (tmp_path / "broken.cr3").write_bytes(b"not a photo")
    info, sheet = app.browse()
    listed = {x["file"]: x for x in info["showing"]}
    assert listed["shot.dng"]["camera"] == "Imago Test" and "error" in listed["broken.cr3"]
    assert info["projects"] == ["r.imago"] and sheet.width > 0
    shot({"op": "develop", "settings": {"black_white": True}})
    info, _ = app.batch(["*.dng", "photo.png", "broken.cr3"], "out", look_from="r.imago", width=100)
    assert [x["to"] for x in info["exported"]] == ["shot.jpg", "photo.jpg"]
    assert [x["from"] for x in info["failed"]] == ["broken.cr3"]
    r, g, b = Image.open(tmp_path / "out/photo.jpg").getpixel((50, 30))
    assert max(r, g, b) - min(r, g, b) <= 3
    info, _ = app.batch(["photo.png"], "out", look_from="r.imago")
    assert "already exists" in info["failed"][0]["error"]
    with pytest.raises(ImagoError, match="outside the folders"):
        app.batch(["/etc/*.png"], "out", look_from="r.imago")


def raster(raw=None):
    return m.Raster(asset="a" * 64 + ".png", width=300, height=200, raw=raw)


def test_auto_keeps_snow_bright_and_ignores_a_sky_with_nothing_in_it():
    snow = np.full((200, 300, 3), 0.7, np.float32)
    snow[150:] = 0.05
    settings = develop.auto_settings(snow, raster())
    assert settings["exposure"] == 0 and settings["highlights"] == 0
    snow[:80] = 1.0
    settings = develop.auto_settings(snow, raster())
    assert settings["exposure"] == 0 and settings["highlights"] == 0


def test_auto_brings_back_a_sky_that_raw_still_holds():
    sky = np.full((200, 300, 3), (0.4, 0.55, 0.8), np.float32)
    sky[120:] = 0.05
    settings = develop.auto_settings(sky, raster(m.Shot(baseline=2)))
    assert settings["exposure"] < 0 and settings["highlights"] < -30


def test_raw_color_follows_the_camera_preview():
    linear = np.full((200, 300, 3), (0.12, 0.16, 0.24), np.float32)
    plain = develop._render(linear, m.Develop(), m.Shot(), (300, 200, 0, 0))
    gray = plain.mean(-1, keepdims=True)
    vivid = Image.fromarray(np.uint8(np.clip(gray + (plain - gray) * 1.2, 0, 1) * 255))
    assert develop.match_color(linear, vivid, m.Shot()) == pytest.approx(1.2, abs=0.06)
    assert develop.match_color(linear, vivid.convert("L"), m.Shot()) == 1
    assert develop.match_color(linear, None, m.Shot()) == 1


def test_white_balance_leaves_blown_raw_highlights_white():
    linear = np.full((200, 300, 3), 1.0, np.float32)
    linear[100:] = 0.2
    out = develop._render(linear, m.Develop(temperature=-40, highlights=-60), m.Shot(), (300, 200, 0, 0))
    assert np.ptp(out[10, 150]) < 0.01
    assert out[190, 150, 2] > out[190, 150, 0] + 0.05


def test_clip_level_follows_the_file_not_the_format():
    def clip(peak, known=None):
        image = np.full((100, 100), 3000, np.uint16)
        image[:20] = peak
        return raw._clip_level(
            SimpleNamespace(white_level=16383, raw_image_visible=image, camera_white_level_per_channel=known)
        )

    assert clip(12650) == 12650
    assert clip(12650, [11222] * 4) == 12650
    assert clip(6000, [11222] * 4) == 11222
    assert clip(6000) == 16383

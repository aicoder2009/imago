import numpy as np
import pytest
from PIL import Image

from imago import pixels
from imago.errors import ImagoError

RED = (210, 30, 30, 255)


def near(a, b, tol=2):
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def test_opening_a_photo_reproduces_it_exactly(app, doc, photo):
    app.export("p.imago", "out.png")
    assert np.array_equal(np.asarray(Image.open(photo)), np.asarray(Image.open(photo.parent / "out.png")))


def test_scaling_down_and_back_is_lossless(app, doc, photo):
    before = app.look("p.imago")[1]
    doc({"op": "transform", "layer": "L1", "scale": 0.1})
    doc({"op": "transform", "layer": "L1", "scale": 10})
    assert np.abs(np.asarray(before, int) - np.asarray(app.look("p.imago")[1], int)).max() <= 1


def test_rotation_is_clockwise_and_about_the_center(blank):
    shape = {
        "op": "add_shape",
        "shape": "rect",
        "x": 40,
        "y": 10,
        "width": 20,
        "height": 80,
        "fill": "red",
        "name": "r",
    }
    _, image = blank(shape, {"op": "transform", "layer": "r", "rotate": 90})
    assert image.getpixel((15, 50)) == (255, 0, 0, 255)
    assert image.getpixel((50, 15)) == (255, 255, 255, 255)
    _, image = blank({"op": "transform", "layer": "r", "rotate": -45})
    assert image.getpixel((75, 25)) == (255, 0, 0, 255)  # Back an eighth: the right end now points up.
    assert image.getpixel((25, 25)) == (255, 255, 255, 255)


def test_perspective_puts_corners_where_asked(blank):
    corners = [[10, 10], [90, 30], [80, 90], [20, 70]]
    report, image = blank(
        {"op": "add_shape", "shape": "rect", "width": 50, "height": 50, "fill": "blue", "name": "card"},
        {"op": "transform", "layer": "card", "corners": corners},
    )
    assert report["layers_added_or_changed"][0]["bounds"] == [10, 10, 80, 80]
    for x, y in corners:
        inside = (round(x + (50 - x) * 0.1), round(y + (50 - y) * 0.1))
        outside = (round(x - (50 - x) * 0.1), round(y - (50 - y) * 0.1))
        assert near(image.getpixel(inside)[:3], (0, 0, 255))
        assert image.getpixel(outside)[:3] == (255, 255, 255)


def test_a_mask_follows_its_layer(doc):
    doc({"op": "select_color", "point": [100, 60]}, {"op": "mask", "layer": "L1"}, {"op": "deselect"})
    report, image = doc({"op": "transform", "layer": "L1", "align": "top_left"})
    x, y, w, h = report["layers_added_or_changed"][0]["bounds"]
    assert (x, y) == (0, 0) and abs(w - 61) <= 1 and abs(h - 61) <= 1
    assert near(image.getpixel((30, 30)), RED)
    assert image.getpixel((100, 60))[3] == 0


def test_select_object_finds_the_disc(doc):
    report, _ = doc({"op": "select_object", "x": 60, "y": 20, "width": 80, "height": 80})
    x, y, w, h = report["selection"]["bounds"]
    assert abs(x - 70) <= 2 and abs(y - 30) <= 2 and abs(w - 61) <= 3 and abs(h - 61) <= 3


def test_adjustments_stay_inside_the_selection(doc):
    _, image = doc(
        {"op": "select_shape", "x": 0, "y": 0, "width": 50, "height": 120},
        {"op": "add_adjustment", "adjustment": {"type": "invert"}},
    )
    assert image.getpixel((10, 10))[0] == 255 - 62
    assert image.getpixel((50, 10))[0] == 72


def test_clipped_adjustment_only_touches_the_layer_below(blank):
    _, image = blank(
        {"op": "add_shape", "shape": "rect", "x": 20, "y": 20, "width": 40, "height": 40, "fill": "red"},
        {"op": "add_adjustment", "adjustment": {"type": "invert"}, "clip": True},
    )
    assert image.getpixel((40, 40))[:3] == (0, 255, 255)
    assert image.getpixel((5, 5))[:3] == (255, 255, 255)


def test_filter_edges_do_not_darken(app):
    app.create("t.imago", None, 100, 100, None)
    _, image = app.edit(
        "t.imago",
        [
            {
                "op": "add_shape",
                "shape": "rect",
                "x": 30,
                "y": 30,
                "width": 40,
                "height": 40,
                "fill": "#ff8000",
                "name": "s",
            },
            {"op": "add_filter", "layer": "s", "filter": {"type": "gaussian_blur", "radius": 6}},
        ],
    )
    r, g, b, a = image.getpixel((30, 50))
    assert 90 < a < 165 and near((r, g, b), (255, 128, 0), 4)


def test_clone_removes_the_disc_on_a_new_layer(doc):
    report, image = doc(
        {"op": "select_shape", "shape": "ellipse", "x": 65, "y": 25, "width": 70, "height": 70},
        {"op": "clone", "dx": -62, "dy": 0},
    )
    assert [x["name"] for x in report["layers_added_or_changed"]] == ["clone"]
    assert near(image.getpixel((100, 60))[:3], (85, 85, 85), 6)
    with pytest.raises(ImagoError, match="dx must be"):
        doc({"op": "clone", "dx": -90, "dy": 0})


def test_heal_fills_from_the_surroundings(doc):
    doc({"op": "paint", "strokes": [[[20, 20]]], "color": "white", "size": 6})
    _, image = doc(
        {"op": "select_shape", "shape": "ellipse", "x": 14, "y": 14, "width": 12, "height": 12}, {"op": "heal"}
    )
    assert near(image.getpixel((20, 20))[:3], (65, 65, 65), 4)


def test_crop_and_resize_move_everything_together(doc):
    doc({"op": "add_text", "text": "Hi", "x": 100, "y": 60, "anchor": "center", "color": "white", "size": 30})
    _, image = doc({"op": "crop", "x": 60, "y": 20, "width": 80, "height": 80}, {"op": "resize_image", "width": 160})
    assert image.size == (160, 160)
    assert near(image.getpixel((80, 35)), RED)
    assert np.asarray(image)[60:100, 50:110, 1].max() > 240


@pytest.mark.parametrize("degrees, spot", [(90, (60, 100)), (180, (100, 60)), (270, (60, 100))])
def test_rotate_canvas(doc, degrees, spot):
    _, image = doc({"op": "rotate_canvas", "degrees": degrees})
    assert image.size == ((120, 200) if degrees != 180 else (200, 120))
    assert near(image.getpixel(spot), RED)


def test_merge_keeps_the_picture(doc):
    _, before = doc({"op": "add_text", "text": "Hi", "x": 10, "y": 10, "color": "white"})
    report, after = doc({"op": "merge", "layers": ["L1", "Hi"]})
    assert report["changed_percent"] == 0
    assert len(report["layers_added_or_changed"]) == 1 and set(report["layers_removed"]) == {"L1", "L2"}


def test_text_updates_keep_the_anchor(blank):
    report, _ = blank({"op": "add_text", "name": "t", "text": "MM", "x": 50, "y": 50, "anchor": "center", "size": 20})
    x, y, w, h = report["layers_added_or_changed"][0]["bounds"]
    assert abs(x + w / 2 - 50) <= 1.5 and abs(y + h / 2 - 50) <= 1.5
    report, _ = blank({"op": "update_content", "layer": "t", "changes": {"text": "MMMM"}})
    x, y, w, h = report["layers_added_or_changed"][0]["bounds"]
    assert abs(x + w / 2 - 50) <= 1.5


@pytest.mark.parametrize(
    "mode, expected",
    [
        ("multiply", 0.125),
        ("screen", 0.625),
        ("overlay", 0.25),
        ("hard_light", 0.25),
        ("difference", 0.25),
        ("add", 0.75),
    ],
)
def test_blend_modes(mode, expected):
    b, s = np.full((1, 1, 3), 0.25, np.float32), np.full((1, 1, 3), 0.5, np.float32)
    assert pixels.blend(mode, b, s)[0, 0, 0] == pytest.approx(expected, abs=1e-5)


NEUTRAL = [
    {"type": "brightness_contrast"}, {"type": "levels"}, {"type": "curves", "points": [[0, 0], [255, 255]]},
    {"type": "exposure", "stops": 0}, {"type": "hue_saturation"}, {"type": "vibrance", "amount": 0},
    {"type": "white_balance"},
]  # fmt: skip


@pytest.mark.parametrize("adjustment", NEUTRAL, ids=lambda a: a["type"])
def test_neutral_adjustments_change_nothing(doc, adjustment):
    report, _ = doc({"op": "add_adjustment", "adjustment": adjustment})
    assert report["changed_percent"] == 0
    assert "no visible pixel changed" in report["warnings"][0]

from pathlib import Path

import pytest
from PIL import Image

from imago.errors import ImagoError

HEIC = Path(__file__).with_name("red-left.heic")


def test_opens_iphone_photos(app, tmp_path):
    (tmp_path / "shot.HEIC").write_bytes(HEIC.read_bytes())
    listing, _ = app.browse(".")
    assert listing["showing"][0]["camera"] == "Apple iPhone 15"
    app.create("h.imago", "shot.HEIC", None, None, None)
    image = app.project("h.imago").render().convert("RGB")
    assert image.size == (120, 80)
    red, blue = image.getpixel((10, 40)), image.getpixel((100, 40))
    assert red[0] > 190 and red[2] < 70
    assert blue[2] > 150 and blue[0] < 80


def test_opens_a_photoshop_file_with_its_layers(app, tmp_path):
    app.create("a.imago", None, 100, 80, "#202020")
    app.edit(
        "a.imago",
        [
            {"op": "add_shape", "shape": "rect", "x": 10, "y": 10, "width": 30, "height": 20, "fill": "#ff0000"},
            {"op": "add_fill", "color": "#00ff00", "name": "tint"},
        ],
    )
    app.edit("a.imago", [{"op": "set_layer", "layer": "tint", "opacity": 40, "blend": "multiply"}])
    app.export("a.imago", "a.psd")
    report = app.create("b.imago", "a.psd", None, None, None)
    state = app.project("b.imago").state
    assert [x.name for x in state.layers][-1] == "tint"
    assert len(state.layers) == 3
    assert state.layers[-1].blend == "multiply"
    assert state.layers[-1].opacity == pytest.approx(40, abs=0.5)
    assert "warnings" not in report
    before = app.project("a.imago").render().convert("RGB")
    after = app.project("b.imago").render().convert("RGB")
    for point in ((0, 0), (20, 15), (60, 60)):
        assert max(abs(x - y) for x, y in zip(before.getpixel(point), after.getpixel(point), strict=True)) <= 2


PRESET = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
    crs:Exposure2012="+0.50" crs:Shadows2012="+30" crs:Sharpness="60" crs:SaturationAdjustmentBlue="-20"
    crs:IncrementalTemperature="+12" crs:GrainAmount="25">
   <crs:ToneCurvePV2012><rdf:Seq><rdf:li>0, 20</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq></crs:ToneCurvePV2012>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>"""


def test_applies_a_lightroom_preset(app, doc, tmp_path):
    (tmp_path / "look.xmp").write_text(PRESET)
    report, _ = doc({"op": "develop", "preset": "look.xmp", "settings": {"shadows": 5}})
    settings = app.project("p.imago").state.layers[0].content.develop
    assert settings.exposure == 0.5
    assert settings.shadows == 5  # what the caller gives wins
    assert settings.temperature == 12
    assert settings.sharpening == 60
    assert settings.curve == [[0, 20], [255, 255]]
    assert settings.color_mix["blue"].saturation == -20
    assert "grain" in str(report)


@pytest.mark.parametrize("content", ["not xml", '<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>', "<a/>"])
def test_refuses_what_is_not_a_preset(doc, tmp_path, content):
    (tmp_path / "bad.xmp").write_text(content)
    with pytest.raises(ImagoError):
        doc({"op": "develop", "preset": "bad.xmp"})


def test_photoshop_files_keep_masks(app, photo, tmp_path):
    app.create("a.imago", "photo.png", None, None, None)
    app.edit(
        "a.imago",
        [{"op": "add_fill", "color": "#0000ff"}, {"op": "select_shape", "x": 0, "y": 0, "width": 100, "height": 120}],
    )
    app.edit("a.imago", [{"op": "mask", "layer": "L2"}])
    app.export("a.imago", "m.psd")
    app.create("b.imago", "m.psd", None, None, None)
    assert app.project("b.imago").state.layers[1].mask
    image = app.project("b.imago").render().convert("RGB")
    assert image.getpixel((10, 10)) == (0, 0, 255)
    assert image.getpixel((190, 10)) != (0, 0, 255)


def test_flat_photoshop_file_opens(app, tmp_path):
    from psd_tools import PSDImage

    PSDImage.frompil(Image.new("RGB", (20, 10), "#336699")).save(tmp_path / "flat.psd")
    app.create("f.imago", "flat.psd", None, None, None)
    assert app.project("f.imago").render().convert("RGB").getpixel((5, 5)) == (0x33, 0x66, 0x99)

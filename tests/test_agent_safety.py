"""What keeps an agent from losing work or being misled."""

import base64
import json

import anyio
import pytest
from mcp import Client
from PIL import Image

from imago.api import Imago
from imago.errors import ImagoError
from imago.server import build_server

TEXT = {"op": "add_text", "text": "Hi", "x": 10, "y": 10, "name": "t"}


def test_a_failing_batch_changes_nothing(app, doc):
    with pytest.raises(ImagoError, match=r"op 1 \(set_layer\) failed.*L1 'photo'"):
        doc(TEXT, {"op": "set_layer", "layer": "nope", "opacity": 5})
    assert len(app.inspect("p.imago")["layers_top_to_bottom"]) == 1


def test_misspelled_fields_are_rejected(doc):
    with pytest.raises(ImagoError, match="colour"):
        doc(TEXT | {"colour": "red"})
    doc(TEXT)
    with pytest.raises(ImagoError, match="siez"):
        doc({"op": "update_content", "layer": "t", "changes": {"siez": 3}})


def test_ambiguous_names_are_rejected(doc):
    doc(TEXT, TEXT)
    with pytest.raises(ImagoError, match="use an id: L2, L3"):
        doc({"op": "delete", "layers": ["t"]})


def test_dry_run_saves_nothing(app, doc):
    report, _ = doc(TEXT, dry_run=True)
    assert report["changed_percent"] > 0
    assert len(app.history("p.imago", "list")["steps"]) == 1


def test_undo_redo_and_checkpoints(app, doc, tmp_path):
    app.history("p.imago", "checkpoint", "clean")
    doc(TEXT)
    doc({"op": "delete", "layers": ["t"]})
    app.history("p.imago", "undo")
    fresh = Imago([tmp_path])  # Another process sees the same thing.
    assert len(fresh.inspect("p.imago")["layers_top_to_bottom"]) == 2
    app.history("p.imago", "go_to", "clean")
    assert len(app.inspect("p.imago")["layers_top_to_bottom"]) == 1
    app.history("p.imago", "redo")
    assert len(app.inspect("p.imago")["layers_top_to_bottom"]) == 2
    app.history("p.imago", "undo")
    with pytest.raises(ImagoError, match="nothing to undo"):
        app.history("p.imago", "undo")


def test_a_stale_writer_cannot_overwrite_newer_work(app, doc, tmp_path):
    other = Imago([tmp_path]).project("p.imago")
    doc(TEXT)
    with pytest.raises(ImagoError, match="changed this project"):
        other.commit(other.state, "stale")


def test_files_outside_the_root_are_refused(app, doc, tmp_path):
    with pytest.raises(ImagoError, match="outside the folders"):
        app.export("p.imago", "../escape.png")
    with pytest.raises(ImagoError, match="outside the folders"):
        doc({"op": "add_image", "path": "/etc/hostname"})
    with pytest.raises(ImagoError, match="outside the folders"):
        doc(TEXT | {"font": "/usr/share/fonts/x.ttf"})
    (tmp_path / "link").symlink_to("/etc")
    with pytest.raises(ImagoError, match="outside the folders"):
        doc({"op": "add_image", "path": "link/hostname"})


def test_export_does_not_overwrite_by_default(app, doc, photo):
    with pytest.raises(ImagoError, match="already exists"):
        app.export("p.imago", "photo.png")


def test_jpeg_export_reports_lost_transparency(app, tmp_path):
    app.create("t.imago", None, 20, 20, None)
    report = app.export("t.imago", "t.jpg", background="#00ff00")
    assert "no transparency" in report["warnings"][0]
    r, g, b = Image.open(tmp_path / "t.jpg").getpixel((5, 5))
    assert g > 250 and r < 5 and b < 5


def test_warnings_for_text_that_will_not_show(blank):
    report, _ = blank(TEXT | {"x": 90, "size": 40})
    assert "runs past the canvas edge" in report["warnings"][0]
    report, _ = blank(TEXT | {"x": 500, "name": "far"})
    assert any("entirely outside" in w for w in report["warnings"])
    report, _ = blank(TEXT | {"text": "\u65e5\u672c", "name": "jp"})
    assert any("no glyphs" in w for w in report["warnings"])


def test_contrast_measures_what_is_behind_the_text(app, blank):
    blank(TEXT | {"color": "black"}, TEXT | {"color": "#dddddd", "y": 60, "name": "faint"})
    good, bad = app.measure("b.imago", None, None, ["t", "faint"])["text"]
    assert good["contrast_typical"] == pytest.approx(21, abs=0.1)
    assert bad["contrast_typical"] < 1.5


def test_opening_applies_exif_rotation(app, tmp_path):
    image = Image.new("RGB", (40, 20), "red")
    exif = Image.Exif()
    exif[0x0112] = 6
    image.save(tmp_path / "turned.jpg", exif=exif)
    assert app.create("e.imago", "turned.jpg", None, None, None)["canvas"] == [20, 40]


def test_over_mcp(photo, tmp_path):
    async def session():
        async with Client(build_server([tmp_path])) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert tools == {"browse", "batch", "create", "inspect", "view", "measure", "edit", "history", "export"}
            await client.call_tool("create", {"project": "m.imago", "image": "photo.png"})
            result = await client.call_tool("edit", {"project": "m.imago", "ops": [TEXT]})
            assert not result.is_error
            report, picture = result.content
            assert json.loads(report.text)["step"] == 2
            assert base64.b64decode(picture.data).startswith(b"\xff\xd8")
            failed = await client.call_tool("edit", {"project": "m.imago", "ops": [{"op": "delete", "layers": ["x"]}]})
            assert failed.is_error and "no layer 'x'" in failed.content[0].text

    anyio.run(session)

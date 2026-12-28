"""The command line, as an agent with a shell uses it."""

import json
import sys
from pathlib import Path

import pytest
from PIL import Image

from imago import cli, reference


@pytest.fixture
def run(tmp_path, photo, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def call(*args, code=0):
        monkeypatch.setattr(sys, "argv", ["imago", *map(str, args)])
        assert cli.main() == code
        out, err = capsys.readouterr()
        return err if code else json.loads(out) if out.startswith("{") else out

    return call


def test_edit_leaves_a_picture_to_look_at(run):
    made = run("create", "p.imago", "--image", "photo.png")
    assert Image.open(made["preview"]).size == (200, 120)
    done = run("edit", "p.imago", '{"op": "crop", "x": 0, "y": 0, "width": 100, "height": 100}')
    assert Image.open(done["preview"]).size == (100, 100) and done["step"] == 2
    undone = run("history", "p.imago", "undo")
    assert Image.open(undone["preview"]).size == (200, 120)
    assert "no op" in run("ops", "corp", code=1)
    assert "cannot read ops" in run("edit", "p.imago", "[oops", code=1)


def test_look_and_measure(run):
    run("create", "p.imago", "--image", "photo.png", "--no-preview")
    assert run("view", "p.imago", "--grid")["picture"].endswith("p.imago/view.jpg")
    assert run("measure", "p.imago", "--point", 100, 60)["points"][0]["color"].startswith("#d21e1e")
    assert "stats" in run("measure", "p.imago", "--region", 0, 0, 50, 50)


def test_paths_anywhere_unless_limited(run, tmp_path, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere")
    run("create", other / "p.imago", "--image", "photo.png")
    assert "outside the folders" in run("--root", tmp_path, "inspect", other / "p.imago", code=1)


def test_batch_has_no_limit_and_can_continue(run, tmp_path, photo):
    for i in range(45):
        Image.new("RGB", (8, 8), (i, 90, 90)).save(tmp_path / f"n{i:02}.png")
    args = ["batch", "n*.png", "--output", "out", "--ops", '{"op": "develop", "settings": {"exposure": 1}}']
    done = run(*args, "--sheet", "sheets/s.jpg")
    assert len(done["exported"]) == 45 and len(done["sheets"]) == 2
    (tmp_path / "out/n07.jpg").unlink()
    again = run(*args, "--skip-existing")
    assert len(again["exported"]) == 1 and again["skipped_existing"] == 44


def test_batch_never_replaces_an_original(run, tmp_path, photo):
    before = photo.read_bytes()
    ops = '{"op": "develop", "settings": {"exposure": 1}}'
    out = run("batch", "photo.png", "--output", ".", "--format", "png", "--overwrite", "--ops", ops)
    assert "original" in out["failed"][0]["error"] and photo.read_bytes() == before


def test_reference_covers_every_op(run):
    _, mapping = reference._schema()
    assert sorted(n for names in reference.GROUPS.values() for n in names) == sorted(mapping)
    assert all(name in run("ops") for name in mapping)
    assert "exposure: number -5..5" in run("ops", "develop")
    assert run("ops", *mapping).count("\n\n") == len(mapping) - 1


def test_skill_installs_and_names_real_ops(run, tmp_path):
    for path in run("install-skill", "--project")["installed"]:
        text = Path(path).read_text(encoding="utf-8")
        assert text.startswith("---\nname: imago\n")
        text += (Path(path).parent / "references/layers.md").read_text(encoding="utf-8")
    _, mapping = reference._schema()
    used = [op for block in text.split("```")[1::2] for op in cli_ops(block)]
    assert used and set(used) <= set(mapping)


def cli_ops(block):
    return [part.split('"')[1] for part in block.split('"op":')[1:]]

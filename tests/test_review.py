import json
import threading
import urllib.error
import urllib.request

import pytest
from PIL import Image

from imago import review


@pytest.fixture
def folders(tmp_path):
    edited, originals = tmp_path / "edited", tmp_path / "originals"
    edited.mkdir()
    originals.mkdir()
    for name in ("IMG_1.jpg", "IMG_2 clear 8K.jpg", "IMG_3.jpg"):
        Image.new("RGB", (40, 30), "gray").save(edited / name)
    for name in ("IMG_1.JPG", "IMG_2.png"):
        Image.new("RGB", (40, 30), "black").save(originals / name)
    (originals / "IMG_1.CR2").write_bytes(b"raw")
    return edited, originals


@pytest.fixture
def page(folders):
    session = review.Review(*folders)
    server = review.server(session, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", session
    server.shutdown()
    server.server_close()


def call(url, body=None, **headers):
    data = json.dumps(body).encode() if body is not None else None
    if data:
        headers = {"Content-Type": "application/json"} | headers
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pairs_edits_with_their_originals(folders):
    session = review.Review(*folders)
    assert [b.name if b else None for b in session.before] == ["IMG_1.JPG", "IMG_2.png", None]


def test_verdicts_are_kept_on_disk(page, folders):
    base, session = page
    assert call(f"{base}/")[0] == 200
    assert call(f"{base}/before/0")[1][:2] == b"\xff\xd8"
    assert call(f"{base}/before/2")[0] == 404
    assert call(f"{base}/after/99")[0] == 404
    assert call(f"{base}/decide", {"index": 0, "verdict": "approved"})[0] == 200
    assert call(f"{base}/decide", {"index": 1, "verdict": "redo", "note": "warmer"})[0] == 200
    summary = review.Review(*folders).summary()
    assert (summary["approved"], summary["undecided"]) == (1, 1)
    assert [(x["file"], x["note"]) for x in summary["redo"]] == [("IMG_2 clear 8K.jpg", "warmer")]
    assert json.loads(call(f"{base}/items")[1])[1]["verdict"] == "redo"


def test_refuses_other_sites(page, folders):
    base, _ = page
    verdict = {"index": 0, "verdict": "approved"}
    assert call(f"{base}/decide", verdict, Origin="https://example.com")[0] == 403
    assert call(f"{base}/decide", verdict, **{"Content-Type": "text/plain"})[0] == 403
    assert call(f"{base}/items", Host="example.com")[0] == 403
    assert not (folders[0] / review.RESULTS).exists()

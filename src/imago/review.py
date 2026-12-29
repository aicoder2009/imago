"""A page on this computer for approving edits, one before and after at a time.

Verdicts are saved beside the edited photos in `imago-review.json`, so they survive a reload and an agent can
read them to redo what was turned down.
"""

from __future__ import annotations

import io
import json
import os
import re
import threading
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from . import raw
from .errors import ImagoError
from .store import read_image

RESULTS = "imago-review.json"
PAGE = Path(__file__).with_name("review.html")
VERDICTS = ("approved", "redo", None)
EDITED = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}
# What to show as the original, best first: the camera's own picture before its RAW.
ORIGINAL = [".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff", ".webp", *sorted(raw.EXTENSIONS)]


class Review:
    def __init__(self, edited: Path, originals: Path | None):
        if not edited.is_dir():
            raise ImagoError(f"'{edited}' is not a folder")
        if originals and not originals.is_dir():
            raise ImagoError(f"'{originals}' is not a folder")
        self.folder = edited
        self.after = sorted(p for p in edited.iterdir() if p.is_file() and p.suffix.lower() in EDITED)
        if not self.after:
            raise ImagoError(f"no edited photos in '{edited}'")
        found: dict[str, list[Path]] = {}
        for p in originals.iterdir() if originals else []:
            if p.is_file() and p.suffix.lower() in ORIGINAL:
                found.setdefault(p.stem.lower(), []).append(p)
        self.before = [self._match(p, found) for p in self.after]
        self._lock = threading.Lock()

    @staticmethod
    def _match(edited: Path, found: dict[str, list[Path]]) -> Path | None:
        stem = edited.stem.lower()
        # "IMG_1 clear 8K" and "IMG_1_edit" came from IMG_1.
        matches = found.get(stem) or found.get(re.sub(r"(?<=\d)[ _-][^\d].*$", "", stem)) or []
        return min(matches, key=lambda p: ORIGINAL.index(p.suffix.lower()), default=None)

    def verdicts(self) -> dict:
        try:
            saved = json.loads((self.folder / RESULTS).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            raise ImagoError(f"cannot read '{self.folder / RESULTS}': {e}") from None
        return saved if isinstance(saved, dict) else {}

    def decide(self, index: int, verdict: str | None, note: str) -> None:
        if verdict not in VERDICTS or not 0 <= index < len(self.after):
            raise ValueError("no such photo or verdict")
        with self._lock:
            saved = self.verdicts()
            name = self.after[index].name
            if verdict or note:
                saved[name] = {"verdict": verdict, "note": note[:2000]}
            else:
                saved.pop(name, None)
            temp = self.folder / f".{RESULTS}.{os.getpid()}.tmp"
            temp.write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.folder / RESULTS)

    def summary(self) -> dict:
        saved = self.verdicts()
        names = [p.name for p in self.after]
        redo = [
            {"file": n, "note": saved[n].get("note", ""), **({"original": str(b)} if b else {})}
            for n, b in zip(names, self.before, strict=True)
            if saved.get(n, {}).get("verdict") == "redo"
        ]
        approved = [n for n in names if saved.get(n, {}).get("verdict") == "approved"]
        return {
            "folder": str(self.folder),
            "photos": len(names),
            "approved": len(approved),
            "redo": redo,
            "undecided": len(names) - len(approved) - len(redo),
        }

    def items(self) -> list[dict]:
        saved = self.verdicts()
        return [
            {"name": p.name, "has_original": b is not None, **saved.get(p.name, {})}
            for p, b in zip(self.after, self.before, strict=True)
        ]


@lru_cache(maxsize=24)
def _picture(path: Path, side: int, _changed: int) -> bytes:
    image = raw.full_preview(path) if raw.is_raw(path) else None
    image = (image or read_image(path)).convert("RGB")
    image.thumbnail((side, side), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


def server(review: Review, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _local(self) -> bool:
            """Refuse other web sites, including one that points its own name at this computer."""
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

        def _send(self, body: bytes, kind: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value: object, status: int = 200) -> None:
            self._send(json.dumps(value).encode(), "application/json", status)

        def do_GET(self) -> None:
            if not self._local():
                return self._json({"error": "refused"}, 403)
            url = urlsplit(self.path)
            try:
                if url.path == "/":
                    return self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/items":
                    return self._json(review.items())
                if found := re.fullmatch(r"/(before|after)/(\d{1,6})", url.path):
                    path = getattr(review, found[1])[int(found[2])]
                    side = 6000 if url.query == "full" else 1600
                    if path:
                        return self._send(_picture(path, side, path.stat().st_mtime_ns), "image/jpeg")
                self._json({"error": "not found"}, 404)
            except (ImagoError, OSError, IndexError, ValueError) as e:
                self._json({"error": str(e)}, 404)

        def do_POST(self) -> None:
            # A form on another site cannot send this content type without being asked about first.
            if not self._local() or self.headers.get("Content-Type") != "application/json":
                return self._json({"error": "refused"}, 403)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if self.path != "/decide" or not 0 < length <= 10_000:
                    raise ValueError("bad request")
                body = json.loads(self.rfile.read(length))
                review.decide(int(body["index"]), body.get("verdict"), str(body.get("note") or ""))
            except (ImagoError, OSError, ValueError, KeyError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            self._json({"saved": True})

    try:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        raise ImagoError(f"cannot serve on port {port}: {e}; pick another with --port") from None

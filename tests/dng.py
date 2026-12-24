"""Write a small but real RAW file, so the tests need no camera files."""

import struct

import numpy as np

WHITE_BALANCE = (2.0, 1.0, 1.5)  # What the sensor's red, green and blue need to make gray.


def write_dng(path, scene: np.ndarray, orientation: int = 1) -> None:
    """`scene` is linear light, (h, w, 3), where 1.0 is as bright as the green pixels can record."""
    h, w = scene.shape[:2]
    sensor = scene / np.array(WHITE_BALANCE)
    mosaic = sensor[..., 1].copy()
    mosaic[0::2, 0::2] = sensor[0::2, 0::2, 0]
    mosaic[1::2, 1::2] = sensor[1::2, 1::2, 2]
    data = np.rint(np.clip(mosaic, 0, 1) * 15000 + 512).astype("<u2").tobytes()
    # The XYZ to camera matrix of a sensor whose colors, once balanced, are exactly linear sRGB.
    to_xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    matrix = np.diag(1 / np.array(WHITE_BALANCE)) @ np.linalg.inv(to_xyz)

    short, long, text, byte, ratio, signed = 3, 4, 2, 1, 5, 10
    size = {short: 2, long: 4, text: 1, byte: 1, ratio: 8, signed: 8}

    def fraction(values, code):
        return b"".join(struct.pack(code, round(float(v) * 10000), 10000) for v in values)

    tags = [
        (254, long, struct.pack("<I", 0)),
        (256, long, struct.pack("<I", w)),
        (257, long, struct.pack("<I", h)),
        (258, short, struct.pack("<H", 16)),
        (259, short, struct.pack("<H", 1)),
        (262, short, struct.pack("<H", 32803)),
        (271, text, b"Imago\0"),
        (272, text, b"Imago Test\0"),
        (273, long, None),
        (274, short, struct.pack("<H", orientation)),
        (277, short, struct.pack("<H", 1)),
        (278, long, struct.pack("<I", h)),
        (279, long, struct.pack("<I", len(data))),
        (33421, short, struct.pack("<2H", 2, 2)),
        (33422, byte, bytes([0, 1, 1, 2])),
        (50706, byte, bytes([1, 4, 0, 0])),
        (50708, text, b"Imago Test\0"),
        (50714, long, struct.pack("<I", 512)),
        (50717, long, struct.pack("<I", 15512)),
        (50721, signed, fraction(matrix.ravel(), "<ii")),
        (50728, ratio, fraction([1 / v for v in WHITE_BALANCE], "<II")),
        (50778, short, struct.pack("<H", 21)),
    ]
    extra_at = 8 + 2 + 12 * len(tags) + 4
    extra = b""
    long_values = sum(len(v) + len(v) % 2 for _, _, v in tags if v and len(v) > 4)
    entries = b""
    for tag, kind, value in tags:
        if value is None:
            value = struct.pack("<I", extra_at + long_values)
        count = len(value) // size[kind]
        if len(value) > 4:
            field = struct.pack("<I", extra_at + len(extra))
            extra += value + b"\0" * (len(value) % 2)
        else:
            field = value.ljust(4, b"\0")
        entries += struct.pack("<HHI", tag, kind, count) + field
    header = b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", len(tags))
    path.write_bytes(header + entries + b"\0" * 4 + extra + data)

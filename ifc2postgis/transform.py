"""Rigid georeferencing transforms for IFC coordinates."""

import math
import re


_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_TRIPLE = re.compile(
    r"({0})\s+({0})\s+({0})".format(_NUMBER),
    re.IGNORECASE,
)
_PAIR = re.compile(
    r"({0})\s+({0})".format(_NUMBER),
    re.IGNORECASE,
)


def _fmt(value):
    text = "{0:.6f}".format(float(value))
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


class RigidTransform:
    """Translate, rotate and uniformly scale coordinates around a pivot."""

    def __init__(
        self,
        dx=0.0,
        dy=0.0,
        dz=0.0,
        rotation=0.0,
        scale=1.0,
        pivot=(0.0, 0.0, 0.0),
    ):
        self.dx = float(dx)
        self.dy = float(dy)
        self.dz = float(dz)
        self.rotation = float(rotation)
        self.scale = float(scale)
        self.pivot = tuple(float(value) for value in pivot)
        if self.scale == 0:
            self.scale = 1.0

    @property
    def is_identity(self):
        return (
            abs(self.dx) < 1e-12
            and abs(self.dy) < 1e-12
            and abs(self.dz) < 1e-12
            and abs(self.rotation) < 1e-12
            and abs(self.scale - 1.0) < 1e-12
        )

    def apply(self, x, y, z=0.0):
        cx, cy, cz = self.pivot
        px = float(x) - cx
        py = float(y) - cy
        pz = float(z) - cz

        scaled_x = px * self.scale
        scaled_y = py * self.scale
        scaled_z = pz * self.scale

        angle = math.radians(self.rotation)
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        rotated_x = scaled_x * cos_a - scaled_y * sin_a
        rotated_y = scaled_x * sin_a + scaled_y * cos_a

        return (
            rotated_x + cx + self.dx,
            rotated_y + cy + self.dy,
            scaled_z + cz + self.dz,
        )

    def transform_wkt(self, wkt):
        if not wkt or self.is_identity:
            return wkt

        def replace_triple(match):
            x, y, z = self.apply(
                float(match.group(1)),
                float(match.group(2)),
                float(match.group(3)),
            )
            return "{0} {1} {2}".format(_fmt(x), _fmt(y), _fmt(z))

        def replace_pair(match):
            x, y, z = self.apply(
                float(match.group(1)),
                float(match.group(2)),
                0.0,
            )
            return "{0} {1}".format(_fmt(x), _fmt(y))

        if re.search(r"\bZ\b", wkt, re.IGNORECASE):
            return _TRIPLE.sub(replace_triple, wkt)
        return _PAIR.sub(replace_pair, wkt)

    def to_dict(self):
        return {
            "dx": self.dx,
            "dy": self.dy,
            "dz": self.dz,
            "rotation": self.rotation,
            "scale": self.scale,
            "pivot": list(self.pivot),
        }

    @classmethod
    def from_dict(cls, values):
        if isinstance(values, cls):
            return values
        if not values:
            return cls()
        pivot = values.get("pivot", (0.0, 0.0, 0.0))
        if len(pivot) != 3:
            pivot = (0.0, 0.0, 0.0)
        return cls(
            dx=values.get("dx", 0.0),
            dy=values.get("dy", 0.0),
            dz=values.get("dz", 0.0),
            rotation=values.get("rotation", 0.0),
            scale=values.get("scale", 1.0),
            pivot=pivot,
        )

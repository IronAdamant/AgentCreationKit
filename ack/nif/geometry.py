"""Build shape geometry (vertices and triangles) for ack.nif.scene.set_geometry: quads, axis-aligned rectangles and
boxes, with normals, tangents and winding the game lights correctly.

Convention (checked in game on Sandbox Room's models): a quad is a corner and two edges, U and V. Seen from the
front, U runs to the right and V runs down, like a texture: u grows along U, v along V. The face looks along V x U,
its triangles are counter-clockwise seen from the front, and its tangent runs with V and its bitangent with U (how
Fallout 4's vertex data stores them).

    from ack.nif import Nif, scene, geometry
    m = geometry.Mesh()
    m.box((-64, -8, 0), (64, 8, 190), uv_per_unit=1 / 256)       # a closed slab, the texture once per 256 units
    scene.set_geometry(nif, scene.find(nif, 'Door02:4'), m.vertices, m.triangles)
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Vertex:
    pos: tuple[float, float, float]
    uv: tuple[float, float] = (0.0, 0.0)
    normal: tuple[float, float, float] = (0.0, 0.0, 1.0)
    tangent: tuple[float, float, float] = (1.0, 0.0, 0.0)
    bitangent: tuple[float, float, float] = (0.0, 1.0, 0.0)
    colour: tuple[int, int, int, int] = (255, 255, 255, 255)


def _sub(a, b): return tuple(a[k] - b[k] for k in range(3))
def _add(a, b): return tuple(a[k] + b[k] for k in range(3))
def _mul(a, s): return tuple(a[k] * s for k in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(sum(c * c for c in a))
    if n == 0:
        raise ValueError('a quad edge has zero length')
    return tuple(c / n for c in a)


class Mesh:
    def __init__(self):
        self.vertices: list[Vertex] = []
        self.triangles: list[tuple[int, int, int]] = []

    def quad(self, corner, U, V, uv0=(0.0, 0.0), uv1=None, uv_per_unit=None, colour=(255, 255, 255, 255)) -> None:
        """One quad: corner is its top-left seen from the front, U its top edge (to the right), V its left edge
        (down). uv runs from uv0 at the corner to uv1 at the far corner; or with uv_per_unit, uv1 = uv0 + the edge
        lengths times uv_per_unit (one number, or (per unit along U, per unit along V))."""
        lu, lv = math.dist(U, (0, 0, 0)), math.dist(V, (0, 0, 0))
        if uv1 is None:
            su, sv = (uv_per_unit, uv_per_unit) if isinstance(uv_per_unit, (int, float)) else (uv_per_unit or (0, 0))
            uv1 = (uv0[0] + lu * su, uv0[1] + lv * sv)
        n = _unit(_cross(V, U))
        t, b = _unit(V), _unit(U)
        o = len(self.vertices)
        for su_, sv_, uv in ((0, 0, uv0), (1, 0, (uv1[0], uv0[1])), (1, 1, uv1), (0, 1, (uv0[0], uv1[1]))):
            pos = _add(_add(tuple(map(float, corner)), _mul(U, su_)), _mul(V, sv_))
            self.vertices.append(Vertex(pos, (float(uv[0]), float(uv[1])), n, t, b, tuple(colour)))
        self.triangles += [(o, o + 3, o + 2), (o + 2, o + 1, o)]

    def rect(self, axis: str, at: float, lo, hi, uv0=(0.0, 0.0), uv1=None, uv_per_unit=None, **kw) -> None:
        """An axis-aligned rectangle on the plane axis = at, facing axis (e.g. '+x', '-z'), over lo..hi of the
        other two axes in x, y, z order. Walls (x, y) have v running down z; floors and ceilings (z) have u along
        +x, and v along -y facing up or +y facing down."""
        sign, ax = (1 if axis[0] == '+' else -1), axis[1]
        (a0, b0), (a1, b1) = lo, hi
        if ax == 'x':      # a: y, b: z
            corner, U = ((at, a0, b1), (0, a1 - a0, 0)) if sign > 0 else ((at, a1, b1), (0, a0 - a1, 0))
            V = (0, 0, b0 - b1)
        elif ax == 'y':    # a: x, b: z
            corner, U = ((a1, at, b1), (a0 - a1, 0, 0)) if sign > 0 else ((a0, at, b1), (a1 - a0, 0, 0))
            V = (0, 0, b0 - b1)
        elif ax == 'z':    # a: x, b: y
            corner, U, V = (((a0, b1, at), (a1 - a0, 0, 0), (0, b0 - b1, 0)) if sign > 0
                            else ((a0, b0, at), (a1 - a0, 0, 0), (0, b1 - b0, 0)))
        else:
            raise ValueError(f'axis {axis!r}: one of +x -x +y -y +z -z')
        self.quad(corner, U, V, uv0, uv1, uv_per_unit, **kw)

    def box(self, lo, hi, faces: str = '+x -x +y -y +z -z', uv_per_unit=None, **kw) -> None:
        """A closed axis-aligned box from lo to hi (x, y, z), its faces looking out; faces picks which to make."""
        x0, y0, z0 = lo
        x1, y1, z1 = hi
        planes = {'+x': (x1, (y0, z0), (y1, z1)), '-x': (x0, (y0, z0), (y1, z1)),
                  '+y': (y1, (x0, z0), (x1, z1)), '-y': (y0, (x0, z0), (x1, z1)),
                  '+z': (z1, (x0, y0), (x1, y1)), '-z': (z0, (x0, y0), (x1, y1))}
        for f in faces.split():
            at, a, b = planes[f]
            self.rect(f, at, a, b, uv_per_unit=uv_per_unit, **kw)

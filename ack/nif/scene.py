"""Nodes and shapes of a Fallout 4 NIF: read them, change them, and print the scene tree.

Every scene object (NiNode and its kinds, BSTriShape and its kinds) starts with the same NiAVObject fields:

    name (string index), extra data refs, controller ref, flags, translation (3f), rotation (3x3f), scale, collision

then a node has its children refs, and a BSTriShape its bounding sphere, skin / shader / alpha refs, vertex
description, counts and vertex + triangle data. Refs are block indices (-1 = none).

    from ack.nif import Nif, scene
    nif = Nif(data)
    root = scene.av(nif, 0)
    scene.set_children(nif, 0, [c for c in root.children if c != 4])   # drop a child
    leaf = scene.find(nif, 'Door02')
    scene.set_translation(nif, leaf, (0, 37, 0))
    scene.set_controller(nif, 0, -1)                                     # nothing animates any more
    out = nif.to_bytes()

Edits keep the block size table right. Blocks no longer referenced stay in the file, unused (the game ignores them).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from .nif import Nif

# BSVertexDesc attribute flags (bits 44-55 of the 64-bit vertex description)
VA_VERTEX, VA_UV, VA_UV2, VA_NORMAL, VA_TANGENT, VA_COLORS, VA_SKINNED, VA_LANDDATA, VA_EYEDATA, VA_FULLPREC = (
    0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80, 0x100, 0x400)
SHAPES = ('BSTriShape', 'BSSubIndexTriShape', 'BSMeshLODTriShape', 'BSDynamicTriShape')


@dataclass
class AV:
    """A scene object's NiAVObject part (and a node's children)."""
    index: int
    type: str
    name: str
    extra: list[int]
    controller: int
    flags: int
    translation: tuple[float, float, float]
    rotation: tuple[float, ...]        # row-major 3x3
    scale: float
    collision: int
    children: list[int] | None         # None: not a node
    end: int                           # offset in the block just past the NiAVObject part (and the children)


def is_node(type_name: str) -> bool:
    return type_name.endswith('Node')


def av(nif: Nif, i: int) -> AV:
    b = nif.block(i)
    typ = nif.type_of(i)
    name_i, ne = struct.unpack_from('<iI', b, 0)
    p = 8
    extra = list(struct.unpack_from(f'<{ne}i', b, p)); p += 4 * ne
    controller, flags = struct.unpack_from('<iI', b, p); p += 8
    translation = struct.unpack_from('<3f', b, p); p += 12
    rotation = struct.unpack_from('<9f', b, p); p += 36
    scale, collision = struct.unpack_from('<fi', b, p); p += 8
    children = None
    if is_node(typ):
        n, = struct.unpack_from('<I', b, p); p += 4
        children = list(struct.unpack_from(f'<{n}i', b, p)); p += 4 * n
    name = nif.strings[name_i] if 0 <= name_i < len(nif.strings) else ''
    return AV(i, typ, name, extra, controller, flags, translation, rotation, scale, collision, children, p)


def _offsets(nif: Nif, i: int) -> dict[str, int]:
    b = nif.block(i)
    ne, = struct.unpack_from('<I', b, 4)
    p = 8 + 4 * ne
    return {'controller': p, 'flags': p + 4, 'translation': p + 8, 'rotation': p + 20, 'scale': p + 56,
            'collision': p + 60, 'children': p + 64}


def _patch(nif: Nif, i: int, field_name: str, fmt: str, *values) -> None:
    b = bytearray(nif.block(i))
    struct.pack_into(fmt, b, _offsets(nif, i)[field_name], *values)
    nif.replace_block(i, bytes(b))


def find(nif: Nif, name: str) -> int:
    """The index of the scene object called name (case-insensitive)."""
    for i, typ, _, _ in nif.block_ranges():
        if is_node(typ) or typ in SHAPES:
            if av(nif, i).name.lower() == name.lower():
                return i
    raise KeyError(f'no node or shape called {name!r}')


def set_translation(nif: Nif, i: int, xyz) -> None:
    _patch(nif, i, 'translation', '<3f', *map(float, xyz))


def set_rotation(nif: Nif, i: int, matrix) -> None:
    """A row-major 3x3 rotation matrix (9 numbers)."""
    _patch(nif, i, 'rotation', '<9f', *map(float, matrix))


def rotation_z(degrees: float) -> tuple[float, ...]:
    """The rotation matrix for a turn about z (as the game turns references: positive is clockwise from above)."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0)


def set_scale(nif: Nif, i: int, scale: float) -> None:
    _patch(nif, i, 'scale', '<f', float(scale))


def set_collision(nif: Nif, i: int, ref: int) -> None:
    """ref -1 removes the object's collision (its collision blocks stay in the file, unused)."""
    _patch(nif, i, 'collision', '<i', ref)


def set_controller(nif: Nif, i: int, ref: int) -> None:
    """ref -1 removes the object's controller: on the root that stops every animation (e.g. a door's Open/Close)."""
    _patch(nif, i, 'controller', '<i', ref)


def set_name(nif: Nif, i: int, name: str) -> None:
    k = nif.string_index(name, add=True)
    b = bytearray(nif.block(i))
    struct.pack_into('<i', b, 0, k)
    nif.replace_block(i, bytes(b))


def set_children(nif: Nif, i: int, children: list[int]) -> None:
    """Replace a node's children list (any length; the block grows or shrinks)."""
    a = av(nif, i)
    if a.children is None:
        raise ValueError(f'block {i} ({a.type}) is not a node')
    b = nif.block(i)
    start = _offsets(nif, i)['children']
    new = struct.pack(f'<I{len(children)}i', len(children), *children)
    nif.replace_block(i, b[:start] + new + b[a.end:])


# --- shapes ---

@dataclass
class Shape:
    av: AV
    center: tuple[float, float, float]
    radius: float
    skin: int
    shader: int
    alpha: int
    desc: int
    num_triangles: int
    num_vertices: int
    data_at: int                         # offset in the block of the vertex data
    trailing: int                        # bytes after the triangles (segments etc.: geometry cannot be replaced)

    @property
    def vertex_flags(self) -> int:
        return (self.desc >> 44) & 0xFFF

    @property
    def vertex_size(self) -> int:
        return (self.desc & 0xF) * 4

    def has(self, flag: int) -> bool:
        return bool(self.vertex_flags & flag)

    def attributes(self) -> list[str]:
        names = {VA_VERTEX: 'position', VA_UV: 'uv', VA_UV2: 'uv2', VA_NORMAL: 'normal', VA_TANGENT: 'tangent',
                 VA_COLORS: 'colour', VA_SKINNED: 'skinned', VA_LANDDATA: 'land', VA_EYEDATA: 'eye',
                 VA_FULLPREC: 'full-precision'}
        return [n for f, n in names.items() if self.vertex_flags & f]


def shape(nif: Nif, i: int) -> Shape:
    a = av(nif, i)
    if a.type not in SHAPES:
        raise ValueError(f'block {i} is a {a.type}, not a shape')
    b = nif.block(i)
    p = a.end
    cx, cy, cz, r = struct.unpack_from('<4f', b, p); p += 16
    skin, shader, alpha = struct.unpack_from('<3i', b, p); p += 12
    desc, = struct.unpack_from('<Q', b, p); p += 8
    nt, nv, size = struct.unpack_from('<IHI', b, p); p += 10
    s = Shape(a, (cx, cy, cz), r, skin, shader, alpha, desc, nt, nv, p, 0)
    s.trailing = len(b) - (p + size) if size else len(b) - p
    return s


def positions(nif: Nif, i: int) -> list[tuple[float, float, float]]:
    s = shape(nif, i)
    b = nif.block(i)
    fmt = '<3f' if s.has(VA_FULLPREC) else '<3e'
    return [struct.unpack_from(fmt, b, s.data_at + k * s.vertex_size) for k in range(s.num_vertices)]


def triangles(nif: Nif, i: int) -> list[tuple[int, int, int]]:
    s = shape(nif, i)
    b = nif.block(i)
    at = s.data_at + s.num_vertices * s.vertex_size
    return [struct.unpack_from('<3H', b, at + 6 * k) for k in range(s.num_triangles)]


def bounds(points) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    pts = list(points)
    return (tuple(min(p[k] for p in pts) for k in range(3)), tuple(max(p[k] for p in pts) for k in range(3)))


def _byte(c: float) -> int:
    return max(0, min(255, int(round((c + 1) / 2 * 255))))


def encode_vertex(s: Shape, v) -> bytes:
    """One vertex in the shape's own layout (ack.nif.geometry.Vertex: pos, uv, normal, tangent, bitangent,
    colour). The bitangent's x, y, z ride in the spare fourth slots of position, normal and tangent."""
    out = bytearray()
    bt = v.bitangent
    tangent = s.has(VA_TANGENT)
    if s.has(VA_FULLPREC):
        out += struct.pack('<4f', *v.pos, bt[0] if tangent else 0.0)
    else:
        out += struct.pack('<4e', *v.pos, bt[0] if tangent else 0.0)
    if s.has(VA_UV):
        out += struct.pack('<2e', *v.uv)
    if s.has(VA_UV2):
        out += struct.pack('<2e', *v.uv)
    if s.has(VA_NORMAL):
        out += bytes([_byte(v.normal[0]), _byte(v.normal[1]), _byte(v.normal[2]), _byte(bt[1]) if tangent else 0])
    if tangent:
        out += bytes([_byte(v.tangent[0]), _byte(v.tangent[1]), _byte(v.tangent[2]), _byte(bt[2])])
    if s.has(VA_COLORS):
        out += bytes(v.colour)
    return bytes(out)


def set_geometry(nif: Nif, i: int, vertices, tris) -> None:
    """Replace a shape's vertices and triangles, in its own vertex layout, with a new bounding sphere around them.
    vertices: ack.nif.geometry.Vertex list; tris: (a, b, c) index triples (counter-clockwise seen from the front).
    The shape keeps its shader (textures, material) and everything else."""
    s = shape(nif, i)
    unsupported = s.vertex_flags & (VA_SKINNED | VA_LANDDATA | VA_EYEDATA)
    if unsupported:
        raise ValueError(f'shape {i}: skinned, land or eye vertex data is not supported ({s.attributes()})')
    if s.trailing:
        raise ValueError(f'shape {i} ({s.av.type}) has {s.trailing} bytes after its triangles (segments): '
                         f'replacing its geometry would break them')
    if len(vertices) > 0xFFFF:
        raise ValueError('a shape holds at most 65535 vertices')
    data = b''.join(encode_vertex(s, v) for v in vertices)
    if vertices and len(data) != len(vertices) * s.vertex_size:
        raise ValueError(f'vertex layout {s.attributes()} encodes to {len(data) // len(vertices)} bytes, the shape '
                         f'says {s.vertex_size}')
    data += b''.join(struct.pack('<3H', *t) for t in tris)
    lo, hi = bounds(v.pos for v in vertices) if vertices else ((0, 0, 0), (0, 0, 0))
    centre = tuple((lo[k] + hi[k]) / 2 for k in range(3))
    radius = max((math.dist(v.pos, centre) for v in vertices), default=0.0)
    b = nif.block(i)
    head = bytearray(b[:s.av.end])
    head += struct.pack('<4f', *centre, radius)
    head += b[s.av.end + 16:s.data_at - 10]
    head += struct.pack('<IHI', len(tris), len(vertices), len(data))
    nif.replace_block(i, bytes(head) + data)


# --- printing ---

def tree(nif: Nif, root: int = 0) -> str:
    """The scene tree from root: each object's index, type, name, position, and for shapes their vertex counts,
    layout and bounds."""
    lines = []

    def walk(i: int, depth: int, seen: set):
        if i < 0 or i in seen:
            return
        seen.add(i)
        a = av(nif, i)
        t = a.translation
        where = '' if t == (0.0, 0.0, 0.0) else f' at ({t[0]:g}, {t[1]:g}, {t[2]:g})'
        if a.scale != 1.0:
            where += f' scale {a.scale:g}'
        notes = []
        if a.collision >= 0:
            notes.append(f'collision {a.collision} {nif.type_of(a.collision)}')
        if a.controller >= 0:
            notes.append(f'controller {a.controller} {nif.type_of(a.controller)}')
        if a.type in SHAPES:
            s = shape(nif, i)
            lo, hi = bounds(positions(nif, i)) if s.num_vertices else ((0, 0, 0), (0, 0, 0))
            notes.append(f'{s.num_vertices} vertices, {s.num_triangles} triangles [{", ".join(s.attributes())}] '
                         f'bounds ({lo[0]:g}, {lo[1]:g}, {lo[2]:g})..({hi[0]:g}, {hi[1]:g}, {hi[2]:g})')
            if s.shader >= 0:
                notes.append(f'shader {s.shader}')
        lines.append(f'{"  " * depth}{i} {a.type} {a.name!r}{where}' + (f'  - {"; ".join(notes)}' if notes else ''))
        for c in a.children or []:
            walk(c, depth + 1, seen)

    walk(root, 0, set())
    return '\n'.join(lines)


def blocks_table(nif: Nif) -> str:
    out = []
    for i, typ, start, end in nif.block_ranges():
        name = ''
        if is_node(typ) or typ in SHAPES:
            name = f' {av(nif, i).name!r}'
        out.append(f'{i:4} {typ:32} {end - start:7} bytes{name}')
    return '\n'.join(out)

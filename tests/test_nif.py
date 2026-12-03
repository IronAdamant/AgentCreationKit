"""NIF string patching: paths are matched case-insensitively and the block table stays valid."""
import os
import tempfile
import unittest
from pathlib import Path

from ack.archive import extract_general
from ack.nif import Nif, geometry, scene

MESHES = Path(os.environ.get('ACK_GAME_DATA', 'D:/Steam/steamapps/common/Fallout 4/Data')) / 'Fallout4 - Meshes.ba2'
BS = chr(92)


class Patch(unittest.TestCase):
    def test_case_insensitive_replace_keeps_structure(self):
        if not MESHES.exists():
            self.skipTest('game meshes archive not found')
        with tempfile.TemporaryDirectory() as d:
            got = extract_general(MESHES, ['meshes' + BS + 'effects' + BS + 'muzlaserrifle01.nif'], d)
            nif = Nif((Path(d) / 'Meshes' / 'Effects' / 'MuzLaserRifle01.nif').read_bytes())
        # The model stores 'textures\effects\gradients\...' (lower case); search with different casing.
        old = BS.join(['textures', 'Effects', 'Gradients', 'WepLaserRed01Grad.dds'])
        new = BS.join(['textures', 'Effects', 'Gradients', 'Test', 'NewGrad.dds'])
        self.assertGreater(nif.replace_sized_string(old, new), 0)
        out = bytes(nif.data)
        again = Nif(out)
        self.assertEqual(again.blocks_offset + sum(again.sizes) + 8, len(out))
        paths = {p.lower() for _, _, p in again.sized_strings()}
        self.assertIn(new.lower(), paths)
        self.assertNotIn(old.lower(), paths)


WALL = BS.join(['meshes', 'interiors', 'hightech', 'lgrooms', 'hitlgrmmid02wall01.nif'])


def _wall(d):
    extract_general(MESHES, [WALL], d)
    return Nif(next(Path(d).rglob('*.nif')).read_bytes())


class Geometry(unittest.TestCase):
    def test_box_faces_look_out_and_wind_counter_clockwise(self):
        m = geometry.Mesh()
        m.box((-10, -20, 0), (10, 20, 30))
        self.assertEqual((len(m.vertices), len(m.triangles)), (24, 12))
        for k, (a, b, c) in enumerate(m.triangles):
            pa, pb, pc = (m.vertices[j].pos for j in (a, b, c))
            n = m.vertices[a].normal
            w = geometry._cross(geometry._sub(pb, pa), geometry._sub(pc, pa))
            self.assertGreater(sum(w[i] * n[i] for i in range(3)), 0, f'triangle {k} winds against its normal')
            centre = [sum(p[i] for p in (pa, pb, pc)) / 3 - (0, 0, 15)[i] for i in range(3)]
            self.assertGreater(sum(centre[i] * n[i] for i in range(3)), 0, f'triangle {k} faces in')


class Scene(unittest.TestCase):
    def setUp(self):
        if not MESHES.exists():
            self.skipTest('game meshes archive not found')

    def test_edit_nodes_and_replace_geometry(self):
        with tempfile.TemporaryDirectory() as d:
            nif = _wall(d)
        root = scene.av(nif, 0)
        self.assertEqual(root.children, [4, 7])
        scene.set_collision(nif, 0, -1)
        scene.set_children(nif, 0, [7])
        scene.set_translation(nif, 7, (1, 2, 3))
        scene.set_name(nif, 7, 'NewFace')
        m = geometry.Mesh()
        m.box((-50, -5, 0), (50, 5, 100), uv_per_unit=1 / 256)
        scene.set_geometry(nif, 7, m.vertices, m.triangles)
        again = Nif(nif.to_bytes())
        self.assertEqual(again.blocks_offset + sum(again.sizes) + 8, len(again.data))
        r = scene.av(again, 0)
        self.assertEqual((r.collision, r.children), (-1, [7]))
        self.assertEqual(scene.find(again, 'newface'), 7)
        self.assertEqual(scene.av(again, 7).translation, (1.0, 2.0, 3.0))
        s = scene.shape(again, 7)
        self.assertEqual((s.num_vertices, s.num_triangles), (24, 12))
        self.assertEqual(scene.bounds(scene.positions(again, 7)), ((-50, -5, 0), (50, 5, 100)))
        self.assertAlmostEqual(s.radius, (50 ** 2 + 5 ** 2 + 50 ** 2) ** 0.5, places=3)
        self.assertIn("NewFace", scene.tree(again))


if __name__ == '__main__':
    unittest.main()

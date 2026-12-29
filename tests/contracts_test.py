"""Cross-command checks on independent synthetic inputs, no live CAD."""
import math
from pathlib import Path
import sys
import tempfile
import unittest

kit = Path(__file__).resolve().parents[1] / 'kit'
sys.path.insert(0, str(kit/'tools'))
import cadquery as cq
import numpy as np
import engineering as e
import inspector_bases
import joint_check
import printcheck
import product_io
import product_mesh
import toolpath
import stepdiff


class Contracts(unittest.TestCase):
    def test_numbers_and_json(self):
        for raw in [b'{"x":{"a":1,"a":2}}', b'[1e700]', b'NaN', b'-Infinity',
                    b'9'*400, b'\xff', b'\xef\xbb\xbf{']:
            with self.assertRaisesRegex(e.Unverified, 'JSON_'):
                e.read_json(raw)
        self.assertEqual(e.read_json(b'\xef\xbb\xbf{"a":1}'), {'a':1})
        for x in (True, False, '1', None, math.inf, math.nan, 10**400):
            self.assertFalse(e.number(x))
        self.assertTrue(e.number(0))

    def test_frames(self):
        matrix = [[0,-1,0,20],[1,0,0,10],[0,0,1,1],[0,0,0,1]]
        xyz = [2,3,4]
        p = toolpath.Frame(matrix)
        expected = [17,12,5]
        self.assertEqual(p.bed(xyz), expected)
        self.assertEqual(p.part(expected), xyz)
        self.assertEqual(product_io.apply(product_io.rigid(matrix), xyz).tolist(), expected)
        from OCP.gp import gp_Pnt
        self.assertEqual(list(gp_Pnt(*xyz).Transformed(inspector_bases.transform(matrix)).Coord()), expected)
        for i,j,bad in [(0,1,True),(1,0,'1'),(1,0,None),(0,1,1),(3,3,0),(0,1,10**300)]:
            m = [r[:] for r in matrix]
            m[i][j] = bad
            for check in (toolpath.Frame, product_io.rigid, inspector_bases.transform):
                with self.assertRaisesRegex(e.Unverified, 'MATRIX_'):
                    check(m)
        # Exchange files and precision datums intentionally have different budgets.
        m = np.eye(4).tolist()
        m[0][0] += 2e-8
        product_io.rigid(m)
        for check in (toolpath.Frame, inspector_bases.transform):
            with self.assertRaisesRegex(e.Unverified, 'MATRIX_RIGID'):
                check(m)

    def test_mesh_diagnosis(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            solid = cq.Solid.makeBox(20, 10, 5)
            step, stl = folder/'part.step', folder/'part.stl'
            solid.exportStep(str(step))
            solid.exportStl(str(stl))
            profile = printcheck.read_card(kit/'examples/profile.json')
            xyz,_,_ = printcheck.parse(stl.read_bytes())
            self.assertEqual(len(product_mesh.shells(xyz)), 1)
            joint_check.read(folder, 'part')
            raw = bytearray(stl.read_bytes())
            raw[96:108], raw[108:120] = raw[108:120], raw[96:108]
            stl.write_bytes(raw)
            xyz,_,_ = printcheck.parse(raw)
            with self.assertRaisesRegex(e.Unverified, 'MESH_ORIENTATION'):
                product_mesh.shells(xyz)
            with self.assertRaisesRegex(e.Unverified, 'MESH_ORIENTATION'):
                joint_check.read(folder, 'part')
            r = printcheck.check(step, stl, profile, 'mm')
            self.assertEqual(r['geometry'], 'fail')
            self.assertIn('MESH_ORIENTATION', r['checks'][-1]['detail'])
            with self.assertRaisesRegex(e.Unverified, 'MESH_OPEN'):
                product_mesh.shells(xyz[1:])
            with self.assertRaisesRegex(e.Unverified, 'STEP_DOCUMENT'):
                stepdiff.validate_document(step.read_bytes()*2)


if __name__ == '__main__':
    unittest.main()

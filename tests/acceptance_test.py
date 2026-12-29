from pathlib import Path
import tempfile
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import requirements as rq
import stepdiff as sd
import cadquery as cq


class Coverage(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f=Path(tmp.name)/'sample.step'
        a=cq.Assembly(name='fixture')
        for name,x in [('tray',0),('guide',8),('attachment',20)]:
            a.add(cq.Solid.makeBox(1,1,1,(x,0,0)),name=name)
        a.export(str(f))
        self.model=rq.Model(f,f.read_bytes())
        self.rule=dict(id='T1',kind='group_travel',label='Test',level='required',
                       moving=['tray'],fixed=['guide'],overrides=[],min_mm=0,allow_touch=False,
                       law=dict(kind='translation',axis=[1,0,0],pivot=[0,0,0],start=0,end=2,step=1),budget=3)

    def verify(self,**change):
        rule=dict(self.rule,**change)
        card=dict(schema='kontur.requirements/1',title='Test',reference_sha256=self.model.sha,requirements=[rule])
        rq.validate(card)
        result=rq.assess(card,self.model,self.model,self.model)
        return result['gate'],result['checks'][0]['now']

    def test_strict_scope(self):
        self.assertEqual(self.verify()[0],'pass')
        gate,result=self.verify(require_all=True)
        self.assertEqual(gate,'unverified')
        self.assertEqual(result['outside'],['attachment'])
        self.assertEqual(result['coverage']['measurements'],3)
        gate,result=self.verify(require_all=True,moving=['tray','attachment'])
        self.assertEqual(gate,'pass')
        self.assertEqual(result['coverage']['measurements'],6)
        self.assertTrue(result['coverage']['all_included'])

    def test_missing_part_does_not_hide_collision(self):
        gate,result=self.verify(require_all=True,law=dict(self.rule['law'],end=8,step=4))
        self.assertEqual(gate,'fail')
        self.assertEqual(result['first_q'],8)
        self.assertEqual(result['outside'],['attachment'])

    def test_strict_boolean_only(self):
        for v in (1,0,None,'yes'):
            with self.assertRaises(sd.Unverified):
                self.verify(require_all=v)


if __name__=='__main__':
    unittest.main()

from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'kit/tools'),str(ROOT/'kit/examples'),str(ROOT/'tests')]
import accept as gate
import product_test
import paths


class Acceptance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/'set'
        self.map=self.root/'map.json'
        self.map.write_bytes(gate.dump(product_test.demo(self.folder)))
        self.ref=self.root/'A.step'
        self.step=self.folder/'assembly.step'
        self.ref.write_bytes(self.step.read_bytes())
        self.plan=self.root/'plan.json'
        self.make()
        self.init()
        self.seq=0

    def make(self,manual=False):
        self.card=self.root/'card.json'
        rules=[dict(kind='inventory',label='Test <img>',id='I',level='required'),
               dict(kind='count',part='tile',target=2,label='Two',id='W',level='wish')]
        if manual:
            rules.append(dict(kind='manual',reason='Manual',id='M',label='Force',level='required'))
        self.card.write_bytes(gate.dump(dict(schema='kontur.requirements/1',title='Test',
            reference_sha256=gate.sha(self.ref.read_bytes()),requirements=rules)))

    def args(self,**kw):
        base=dict(step=None,init=False,reference=None,previous=None,expect_plan=None,out=None,package=None,
                  map=None,title=None,card=None,path_card=None,plan=self.plan)
        return SimpleNamespace(**dict(base,**kw))

    def init(self,**kw):
        if self.plan.exists():
            self.plan=self.plan.with_name('new'+self.plan.name)
        opts=dict(init=True,reference=self.ref,card=[self.card])
        code,response=gate.execute(self.args(**dict(opts,**kw)))
        self.assertEqual(code,0)
        self.assertFalse(response['accepted'])
        self.pin=response['plan_sha256']

    def check(self,expected,**kw):
        self.seq+=1
        args=dict(step=self.step,out=self.root/str(self.seq),expect_plan=self.pin)
        a=self.args(**dict(args,**kw))
        code,x=gate.execute(a)
        report=gate.read((a.out/'report.json').read_bytes())
        self.assertEqual(code,expected,report['checks'][-1])
        self.assertEqual(x['accepted'],expected==0)
        self.assertEqual(report['code'],code)
        self.assertNotIn('<img>',(a.out/'index.html').read_text('utf8'))
        return report

    def test_decisions(self):
        r=self.check(0)
        self.assertEqual(r['wish']['fail'],1)
        self.check(2,expect_plan=None)
        self.check(2,expect_plan='0'*64)
        self.check(2,previous=self.root/'absent')
        self.check(2,package=self.folder)
        self.make(True)
        self.check(2)
        self.init()
        self.check(2)

    def test_changed_files(self):
        self.ref.write_bytes(b'changed')
        self.check(2)
        self.ref.write_bytes(self.step.read_bytes())
        self.card.write_bytes(self.card.read_bytes()+b' ')
        self.check(2)
        self.plan.write_bytes(b'{"a":1,"a":2}')
        self.check(2,expect_plan=None)

    def test_stale(self):
        with self.assertRaises(gate.Unverified):
            gate.execute(self.args(step=self.step,out=self.root,expect_plan=self.pin))
        with self.assertRaises(FileExistsError):
            gate.execute(self.args(init=True,reference=self.ref,card=[self.card]))
        with self.assertRaises(gate.Unverified):
            self.init(card=[self.card,self.card])

    def test_mixed(self):
        extra=self.root/'extra.json'
        card=gate.read(self.card.read_bytes())
        card['requirements'][1]['level']='required'
        extra.write_bytes(gate.dump(card))
        self.init(card=[self.card,extra])
        self.card.unlink()
        r=self.check(1)
        self.assertEqual((r['required']['fail'],r['required']['unverified']),(1,1))
        with patch.object(gate.rq,'execute',side_effect=RuntimeError('test')):
            self.check(3)

    def test_report_and_mutation(self):
        original=gate.rq.execute
        def change(a):
            code,s=original(a)
            self.step.write_bytes(b'changed')
            return code,s
        with patch.object(gate.rq,'execute',change):
            self.check(2)
        self.step.write_bytes(self.ref.read_bytes())
        def lie(a):
            code,s=original(a)
            s['sha256']='0'*64
            return code,s
        with patch.object(gate.rq,'execute',lie):
            self.check(2)

    def test_motion_audit(self):
        import cadquery as cq
        path=self.root/'motion.step'
        a=cq.Assembly(name='Pair')
        for n,x in [('tray',0),('stop',8),('outside',20)]:
            a.add(cq.Solid.makeBox(1,1,1,(x,0,0)),name=n)
        a.export(str(path))
        r=dict(id='T1',kind='group_travel',label='Test',level='required',moving=['tray'],fixed=['stop'],
               overrides=[],min_mm=0,allow_touch=False,budget=3,
               law=dict(kind='translation',axis=[1,0,0],pivot=[0,0,0],start=0,end=2,step=1))
        card=dict(schema='kontur.requirements/1',title='Motion',reference_sha256=gate.sha(path.read_bytes()),requirements=[r])
        self.card.write_bytes(gate.dump(card))
        self.init(reference=path)
        out=self.check(0,step=path)
        self.assertEqual(out['checks'][0]['now']['coverage']['included'],2)
        original=gate.rq.execute
        def corrupt(a):
            result=original(a)
            f=a.out/'report.json'
            data=gate.read(f.read_bytes())
            data['moves'][0]['samples'][1]['q']=1.5
            f.write_bytes(gate.dump(data))
            return result
        with patch.object(gate.rq,'execute',corrupt):
            self.check(2,step=path)
        r['require_all']=True
        self.card.write_bytes(gate.dump(card))
        self.init(reference=path)
        self.check(2,step=path)
        r['overrides']=[dict(ids=['tray','stop'],min_mm=0,allow_touch=False,contact_at=['start'])]
        self.card.write_bytes(gate.dump(card))
        self.init(reference=path)
        row=self.check(1,step=path)['checks'][0]
        self.assertEqual(row['now']['conflict']['kind'],'missing_contact')

    def test_delivery(self):
        self.init(map=self.map,package=self.folder)
        self.check(0,package=self.folder)
        self.check(2)
        rogue=self.folder/'spare.stl'
        rogue.write_bytes((self.folder/'tile.stl').read_bytes())
        self.check(1,package=self.folder)
        rogue.unlink()
        self.step.write_bytes(self.step.read_bytes()+b'\n')
        self.check(1,step=self.ref,package=self.folder)
        self.step.write_bytes(self.ref.read_bytes())
        (self.folder/'tile.stl').unlink()
        self.check(1,package=self.folder)

    def test_paths(self):
        folder=self.root/'paths'
        paths.generate(folder)
        self.init(path_card=[folder/'nominal.json'])
        self.check(0)
        self.step.write_bytes(self.step.read_bytes()+b'\n')
        self.check(2)
        self.step.write_bytes(self.ref.read_bytes())
        self.init(path_card=[folder/'missing.json'])
        self.check(1)


if __name__=='__main__':
    unittest.main()

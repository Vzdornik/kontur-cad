import sys
import unittest
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import cadquery as cq
import features as ft
import capture as cap
import requirements as rq
from stepdiff import Unverified


class Capture(unittest.TestCase):
    def make(self,shift=0,base=0,holes=(6,20),depth=4,radius=2,reverse=False,rotate=False):
        a=cq.Assembly(name='Fixture')
        block=cq.Solid.makeBox(30,18,8)
        for x in holes:
            block=block.cut(cq.Solid.makeCylinder(radius,depth+1,(x,9,8-depth)))
        if rotate:
            block=block.rotate((15,9,4),(15,9,5),90)
        parts=[('plate',block.translate((shift,0,0))),('pin',cq.Solid.makeCylinder(2,8,(40+base,0,0)))]
        for n,s in parts[::-1] if reverse else parts:
            a.add(s,name=n)
        p=Path(self.tmp.name)/'sample.step'
        a.export(str(p))
        return rq.Model(p,p.read_bytes())

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref=self.make()
        self.d=ft.suggest(self.ref,'Fixture')
        self.rows=self.d['proposals']
        self.bores=[x for x in self.rows if x['rule']['kind']=='bore_lock']
        self.x=min(self.bores,key=lambda x:x['nominal']['a'][0])['rule']
        self.c=dict(id=self.x['id'],level='required',tol=.1)

    def test_geometry(self):
        self.assertEqual(len(self.bores),2)
        r=dict(self.x,tol=.1)
        for kwargs,expected in [({'reverse':True},'pass'),({'shift':.1},'pass'),({'shift':.101},'fail'),
                ({'depth':4.2},'fail'),({'radius':2.06},'fail'),({'holes':(6,)},'pass'),
                ({'holes':()},'fail'),({'holes':(20,)},'fail'),({'holes':(0,)},'fail')]:
            self.assertEqual(rq.check(r,self.make(**kwargs),self.ref)['status'],expected,kwargs)
        self.assertEqual(rq.check(dict(r,feature='0'*20),self.ref,self.ref)['status'],'unverified')

    def test_selection(self):
        def confirm(choices,sha=self.ref.sha):
            return cap.approve(self.ref,self.d,dict(choices=choices,reference_sha256=sha))
        c=self.c
        self.assertEqual(len(confirm([c])['requirements']),1)
        for items in [[],[c,c],[dict(c,id='bad')],[dict(c,level='wish')],[dict(c,part='pin')],
                      [dict(id=c['id'],level='required')]]+[[dict(c,tol=t)] for t in (True,-1,None,float('inf'),float('nan'))]:
            with self.assertRaises(Unverified):
                confirm(items)
        with self.assertRaises(Unverified):
            confirm([c],'0'*64)

    def test_binding(self):
        from types import SimpleNamespace
        root=Path(self.tmp.name)
        s=root/'selection.json'
        a=SimpleNamespace(step=self.ref.file,title='Test',selection=None,out=root/'draft')
        self.assertEqual(cap.execute(a)['selected'],0)
        self.assertFalse((a.out/'requirements.json').exists())
        with self.assertRaises(Unverified):
            cap.execute(a)
        a.out=root/'chosen'
        a.selection=s
        s.write_text('{"choices":[],"choices":[]}',encoding='utf8')
        with self.assertRaises(Unverified):
            cap.execute(a)
        s.write_bytes(cap.encode(dict(reference_sha256=self.ref.sha,choices=[self.c])))
        chosen=cap.execute(a)
        b=SimpleNamespace(step=a.step,out=root/'check',reference=a.step,card=a.out/'requirements.json',
                          previous=None,expect_card=chosen['card_sha256'])
        raw=a.step.read_bytes()
        self.make(shift=1)
        with self.assertRaises(Unverified):
            rq.execute(b)
        b.reference=root/'original.step'
        # Restore the actual as-exported reference from a separate file for the card pin test.
        b.reference.write_bytes(raw)
        b.expect_card='0'*64
        with self.assertRaises(Unverified):
            rq.execute(b)
        b.expect_card=chosen['card_sha256']
        self.assertEqual(rq.execute(b)[0],1)

    def test_relative(self):
        r=dict(next(x['rule'] for x in self.rows if x['rule']['kind']=='datum_lock' and x['rule']['part']=='plate'),base='pin',tol=.05)
        for shift,base,status in [(2,2,'pass'),(2,0,'fail'),(0,1,'fail')]:
            self.assertEqual(rq.check(r,self.make(shift,base),self.ref)['status'],status)
        self.assertEqual(rq.check(dict(r,base='lost'),self.ref,self.ref)['status'],'unverified')
        with self.assertRaises(Unverified):
            ft.validate(dict(r,base='plate'))

    def test_planes(self):
        r=dict(next(x['rule'] for x in self.rows if x['rule']['kind']=='plane_lock' and
                    x['rule']['part']=='plate' and x['nominal']['normal']==[1,0,0]),tol=.1)
        for kwargs,status in [({},'pass'),({'shift':.05},'pass'),({'shift':.2},'fail'),({'rotate':True},'fail')]:
            self.assertEqual(rq.check(r,self.make(**kwargs),self.ref)['status'],status)

    def test_ambiguity(self):
        for holes in [(6,6+5),(13,)]:
            self.assertEqual(rq.check(dict(self.x,tol=7),self.make(holes=holes),self.ref)['status'],'unverified')
        with self.assertRaises(Unverified):
            cap.approve(self.ref,self.d,dict(reference_sha256=self.ref.sha,choices=[dict(self.c,tol=14)]))

    def test_split_wall(self):
        cutter=cq.Solid.makeCylinder(2,6,(6,9,3))
        key=self.ref.unique('plate')
        current=self.make()
        body=current.bodies[key].cut(cutter)
        current.bodies[key]=body
        self.assertEqual(len(list(ft.cylinder_faces(body))),3)
        self.assertEqual(len(list(ft.cylinders(body))),2)
        r=rq.check(dict(self.x,tol=.05),current,self.ref)
        self.assertEqual(r['status'],'fail')
        self.assertEqual(r['observed']['length'],5)
        two=cq.Compound.makeCompound([cq.Solid.makeBox(30,18,3,(0,0,z)).cut(
            cq.Solid.makeCylinder(2,8,(6,9,-1))) for z in [0,3]])
        self.assertEqual(len(list(ft.cylinders(two))),2)

    def test_identity(self):
        self.assertEqual(self.d,ft.suggest(self.ref,'Fixture'))
        current=self.make()
        current.names=dict.fromkeys(current.names,'plate')
        current.counts=rq.Counter(current.names.values())
        d=ft.suggest(current,'Fixture')
        self.assertEqual(len(d['skipped']),2)
        self.assertEqual(len(d['proposals']),1)
        self.assertEqual(rq.check(dict(self.x,tol=0),current,self.ref)['status'],'unverified')


if __name__=='__main__':
    unittest.main()

"""Kit-only tests. No external example files or CAD session."""
from copy import deepcopy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import components as c
import viewer
import groups
from stepdiff import Unverified

block=c.cq.Solid.makeBox
db=c.read_catalog()


def motion_card():
    return dict(label='Test',moving=['slider','dog'],fixed=['base','stop'],min_mm=.2,allow_touch=False,
                motion=dict(kind='translation',axis=[1,0,0],pivot=[0,0,0],start=0,end=5,step=1.5),
                budget=5,overrides=[])


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.bodies=dict(slider=block(3,3,1),dog=block(4,1,1,(0,0,1)),base=block(20,4,1,(0,0,-1)),
                         stop=block(1,1,1,(8.5,0,1.1)),spare=block(1,1,1,(-5,0,0)))
        self.card=motion_card()
        self.card['overrides']=[dict(ids=['slider','base'],allow_touch=True,min_mm=0)]

    def test_second_member_collision_and_legal_contact(self):
        data=viewer.check_motion(self.card,self.bodies)
        self.assertEqual(data['outside'],['spare'])
        self.assertEqual([s['q'] for s in data['samples']],[0,1.5,3,4.5,5])
        self.assertEqual(data['status'],'violation')
        self.assertEqual([s['bad'] for s in data['samples']],[False,False,False,True,True])
        self.assertEqual(data['samples'][-2]['kind'],'touch')
        last=data['samples'][-1]
        self.assertEqual(data['pairs'][last['pair']]['ids'],['dog','stop'])
        self.assertAlmostEqual(last['volume_mm3'],.45)
        self.assertTrue(last['hit'])

    def test_negative_and_missing_contact(self):
        self.card['motion']['end']=-5
        data=viewer.check_motion(self.card,self.bodies)
        self.assertEqual(data['status'],'clear_samples')
        self.assertEqual(data['samples'][-1]['q'],-5)
        self.card['overrides'].append(dict(ids=['dog','stop'],min_mm=0,allow_touch=False,contact_at=['end']))
        data=viewer.check_motion(self.card,self.bodies)
        self.assertEqual(data['samples'][-1]['kind'],'missing_contact')
        self.assertEqual(data['status'],'violation')

    def test_wrong_inputs(self):
        for bad in [dict(moving=[]),dict(fixed=['base','base']),dict(fixed=['dog']),dict(budget=True),
                    dict(moving=['absent']),dict(budget=4),dict(overrides=self.card['overrides']*2),
                    dict(allow_touch=True),dict(extra=1),dict(overrides=[dict(ids=['slider','dog'],min_mm=0,allow_touch=True)]),
                    dict(overrides=[dict(ids=['dog','base'],min_mm=.1,allow_touch=False,contact_at=['end'])])]:
            with self.subTest(bad=bad),self.assertRaises(Unverified):
                viewer.check_motion(dict(self.card,**bad),self.bodies)
        for kw in [dict(start=1),dict(axis=[0]*3),dict(step=False),dict(end=float('nan')),dict(pivot=[0])]:
            with self.assertRaises(Unverified):
                viewer.check_motion(dict(self.card,motion=dict(self.card['motion'],**kw)),self.bodies)

    def test_rotating_attachment(self):
        self.card.update(overrides=[],motion=dict(kind='rotation',pivot=[3,7,0],axis=[0,0,2],start=0,end=90,step=45))
        solids=dict(slider=block(1,1,1,(4,7,0)),dog=block(1,1,1,(8,7,0)),
                    base=block(1,1,1,(3,4,0)),stop=block(1,1,1,(2,12,0)))
        data=viewer.check_motion(self.card,solids)
        self.assertEqual([s['bad'] for s in data['samples']],[False,False,True])
        self.assertAlmostEqual(data['samples'][-1]['volume_mm3'],1)

    def test_multiple_hits(self):
        solids=dict(slider=block(1,1,1),dog=block(1,1,1,(0,4,0)),
                    base=block(1,1,1,(5,0,0)),stop=block(1,1,1,(5,4,0)))
        last=viewer.check_motion(self.card,solids)['samples'][-1]
        self.assertAlmostEqual(last['volume_mm3'],2)
        self.assertEqual(sum(r['bad'] for r in last['pairs']),2)

    def test_template_bounds(self):
        for wrong in [dict(count=0),dict(count=7),dict(count=1.5),dict(count=1),dict(count=5),
                      dict(inset=5),dict(axial=1),dict(radial=.01),dict(opening=121),dict(wall=1),
                      dict(lid=6),dict(h=18),dict(step_deg=.01)]:
            card=c.template(db,'embedded_hinge')
            card['params'].update(wrong)
            with self.subTest(params=wrong),self.assertRaises(Unverified):
                c.Node(db,card)

    def test_stops_and_pins(self):
        for d,angle,lid in [('pin8',110,4),('pin10',110,4),('pin10',120,5),('pin8',120,5)]:
            card=c.template(db,'embedded_hinge')
            card['select']['pin']=d
            card['params'].update(count=1,inset=50,opening=angle,lid=lid,step_deg=10)
            node=c.Node(db,card)
            r=next(r for r in node.rules if r['kind']=='group_travel')
            spec=groups.specification(r,lambda k:k)
            result=viewer.check_motion(spec,node.shapes)
            self.assertEqual(result['status'],'clear_samples')
            self.assertEqual(result['samples'][-1]['kind'],'touch')
            step=deepcopy(spec)
            step['motion'].update(end=angle+1,step=angle+1)
            last=viewer.check_motion(step,node.shapes)['samples'][-1]
            self.assertTrue(last['bad'])
            self.assertGreater(last['volume_mm3'],0)

    def test_card_validation(self):
        r=dict(self.card,kind='group_travel',id='A',level='required')
        r['law']=r.pop('motion')
        card=dict(schema='kontur.requirements/1',reference_sha256='0'*64,title='Test',requirements=[r])
        c.rq.validate(card)
        r['fixed'].append('dog')
        with self.assertRaises(Unverified):
            c.rq.validate(card)

    def test_pinned_previous_catalog(self):
        card=c.template(db,'seat')
        card['catalog_sha256']='859493b14144da8c77f5f85064461b17047cef766a3a87581ad317ab4546184b'
        self.assertAlmostEqual(c.Node(db,card).metrics['pocket_d'],22.2)
        with self.assertRaises(Unverified):
            c.Node(db,dict(c.template(db,'embedded_hinge'),catalog_sha256=card['catalog_sha256']))


if __name__=='__main__':
    unittest.main()

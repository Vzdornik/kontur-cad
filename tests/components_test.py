"""Black-box fixtures for the neutral node library."""
from pathlib import Path
import argparse
import json
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import components as c
import cadquery as cq

DB=c.read_catalog()


class Tests(unittest.TestCase):
    def test_nodes(self):
        with tempfile.TemporaryDirectory() as t:
            for name,count in dict(hinge=4,seat=3,joint=10,slide=5,pull=2,latch=6,lid=2).items():
                with self.subTest(name=name):
                    out=Path(t)/name
                    card=c.template(DB,name)
                    code,result=c.generate(DB,card,out)
                    self.assertEqual(code,0)
                    self.assertEqual(result['physical'],'unverified')
                    self.assertEqual(c.sha(out/'requirements.json'),result['card_sha256'])
                    self.assertEqual(c.sha(out/'assembly.step'),result['sha256'])
                    data=json.loads((out/'report.json').read_bytes())
                    self.assertEqual(len(data['parts']),count)
                    self.assertIn('1.13.0',(out/'index.html').read_text('utf8').split('<body>')[1][:900])
                    self.assertEqual(data['audit']['wish']['unverified'],1)
                    self.assertEqual(len([r for r in data['audit']['checks']
                                          if r['rule']['kind'] in ('no_overlap','gap')]),count*(count-1)//2)
                    if name=='joint':
                        self.assertEqual([x['quantity'] for x in data['library']['bom']],[4,4])
                        c.nodes.joint.read_card(out/'insert_joint.json')
                    if name=='slide':
                        self.assertEqual(data['library']['bom'][0]['quantity'],1)
                        self.assertEqual(data['moves'][0]['samples'][-1]['q'],400)
                    with self.assertRaises(c.sd.Unverified):
                        c.generate(DB,card,out)

    def test_limits(self):
        for name,param,value in [('slide','depth',403),('hinge','thickness',7.9),('pull','thickness',15),
                                 ('pull','offset',40),('lid','plug',28),('joint','depth',6.5),
                                 ('seat','radial',0),('latch','pitch',39),('hinge','start_deg',160),
                                 ('seat','base',True),('lid','extra',10),('lid','x',float('nan'))]:
            card=c.template(DB,name)
            card['params'][param]=value
            with self.subTest(param=param),self.assertRaises(c.sd.Unverified):
                c.Node(DB,card)
        for key,value in [('select',{'bearing':'pin8'}),('catalog_sha256','0'*64),('params',{})]:
            with self.assertRaises(c.sd.Unverified):
                c.Node(DB,dict(c.template(DB,'seat'),**{key:value}))

    def test_replacements(self):
        card=c.template(DB,'hinge')
        card['select']['pin']='pin10'
        card['params'].update(length=72,thickness=6)
        self.assertAlmostEqual(c.Node(DB,card).metrics['bore'],10.4)
        card=c.template(DB,'seat')
        card['select']['bearing']='skf6000'
        revised=c.Node(DB,card)
        self.assertAlmostEqual(revised.metrics['pocket_d'],26.2)
        self.assertAlmostEqual(revised.metrics['shaft_d'],9.9)

    def test_collision(self):
        with tempfile.TemporaryDirectory() as t:
            card=c.template(DB,'hinge')
            card['params']['start_deg']=25
            out=Path(t)/'trial'
            code,_=c.generate(DB,card,out)
            self.assertEqual(code,1)
            data=json.loads((out/'report.json').read_bytes())
            self.assertAlmostEqual(data['moves'][0]['samples'][0]['volume_mm3'],17.494,places=3)
            self.assertEqual(data['audit']['required']['fail'],2)

    def test_gap_boundary(self):
        class Pair:
            def unique(self,name):
                return name
        model=Pair()
        a=cq.Solid.makeBox(10,10,10)
        rule=dict(kind='gap',min_mm=.2,pair=['a','b'])
        for offset,status in [(10.2,'pass'),(10.199999,'fail'),(10,'fail'),(9.8,'fail')]:
            model.bodies={'a':a,'b':a.translate((offset,0,0))}
            self.assertEqual(c.rq.check(rule,model,model)['status'],status)

    def test_inventory_keys(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            card=c.template(DB,'lid')
            output=root/'base'
            c.generate(DB,card,output)
            node=c.Node(DB,card)
            node.shapes={'mesh':node.shapes['body'],'hit':node.shapes['cap']}
            node.export(root/'different.step')
            args=argparse.Namespace(card=output/'requirements.json',reference=output/'assembly.step',
                                    previous=None,step=root/'different.step',expect_card=None,out=root/'new')
            code,_=c.rq.execute(args)
            self.assertEqual(code,1)
            result=json.loads((args.out/'report.json').read_bytes())
            self.assertEqual(result['audit']['checks'][0]['now']['extra'],{'mesh':1,'hit':1})

    def test_equal_volume(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            card=c.template(DB,'pull')
            base=c.Node(DB,card)
            folder=root/'old'
            c.generate(DB,card,folder)
            card['params']['offset']=7
            shifted=c.Node(DB,card)
            self.assertAlmostEqual(shifted.shapes['panel'].Volume(),base.shapes['panel'].Volume())
            base.shapes['panel']=shifted.shapes['panel']
            step=root/'shift.step'
            base.export(step)
            args=argparse.Namespace(card=folder/'requirements.json',reference=folder/'assembly.step',
                                    previous=None,step=step,expect_card=None,out=root/'new')
            code,data=c.rq.execute(args)
            self.assertEqual(code,1)
            self.assertEqual(data['changes']['new'],1)
            self.assertEqual(data['required']['fail'],1)


if __name__=='__main__':
    unittest.main()

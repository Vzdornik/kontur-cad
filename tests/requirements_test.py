"""Small independent two-block fixture. No personal models needed."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import cadquery as cq
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import requirements as rq


def save_assembly(file,names):
    assembly=cq.Assembly(name='kit')
    for name,x in names:
        block=cq.Workplane('XY').box(10,12,8).val().translate((x,0,0))
        assembly.add(block,name=name)
    assembly.export(str(file))


def fixture(folder):
    folder.mkdir()
    save_assembly(folder/'base.step',[('slider',0),('stop',16)])
    save_assembly(folder/'changed.step',[('stop',16),('slider',3)])
    save_assembly(folder/'missing.step',[('slider',0),('other',16)])
    rules=[]
    def add(key,kind,level='required',**kw):
        rules.append(dict(id=key,label=key,level=level,kind=kind,**kw))
    pair=['slider','stop']
    add('X','position',part='slider',axis='X',limit=dict(lock=.1))
    add('Y','size',part='slider',axis='Y',limit=dict(min=11,max=13))
    add('G','gap',pair=pair,min_mm=4)
    law=dict(kind='translation',axis=[1,0,0],pivot=[0,0,0],start=0,end=4,step=1,resolution=.08)
    add('M','travel',law=law,budget=128,pair=pair,min_mm=0)
    add('V','volume',part='stop',limit=dict(value=960,tol=.0001))
    add('N','count',part='slider',target=1)
    add('I','inventory')
    add('W','gap','wish',pair=pair,min_mm=7)
    spec=dict(schema='kontur.requirements/1',reference_sha256=rq.viewer.digest((folder/'base.step').read_bytes()),
              title='Опыт с двумя блоками',requirements=rules)
    (folder/'rules.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf8')
    return spec


class Requirements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t=tempfile.TemporaryDirectory()
        cls.addClassCleanup(t.cleanup)
        cls.folder=Path(t.name)/'sample'
        cls.card=fixture(cls.folder)
        def model(n):
            p=cls.folder/(n+'.step')
            return rq.Model(p,p.read_bytes())
        cls.ref=model('base')
        cls.bad=model('changed')
        cls.miss=model('missing')

    def test_reordered_and_restored(self):
        rq.validate(self.card)
        data=rq.assess(self.card,self.ref,self.ref,self.bad)
        self.assertEqual(data['gate'],'fail')
        self.assertEqual(data['changes']['new'],3)
        rows={r['rule']['id']:r['now'] for r in data['checks']}
        self.assertEqual(rows['X']['ids'],['1/2'])
        self.assertAlmostEqual(rows['X']['delta'],3)
        self.assertAlmostEqual(rows['G']['value'],3)
        self.assertAlmostEqual(rows['M']['intersection'],96)
        back=rq.assess(self.card,self.ref,self.bad,self.ref)
        self.assertEqual(back['gate'],'pass')
        self.assertEqual(back['changes']['fixed'],3)
        self.assertEqual(back['wish']['fail'],1)
        self.assertEqual(back['required']['pass'],7)
        # Repeated defect cannot promote the previous part to a new reference.
        x=rq.assess(self.card,self.ref,self.bad,self.bad)['checks'][0]
        self.assertEqual(x['change'],'persistent')
        self.assertEqual(x['now']['status'],'fail')

    def test_missing_and_ambiguity(self):
        data=rq.assess(self.card,self.ref,self.ref,self.miss)
        self.assertEqual(data['gate'],'fail')
        self.assertEqual(data['required']['unverified'],3)
        self.assertEqual(data['checks'][6]['now']['missing'],{'stop':1})
        self.assertEqual(rq.change('fail','unverified'),'lost')
        self.assertEqual(rq.change('unverified','pass'),'confirmed')
        class Duplicate:
            names={'a':'slider','b':'slider'}
        with self.assertRaises(rq.Unverified):
            rq.Model.unique(Duplicate(),'slider')

    def test_manual_unknown_and_low_budget(self):
        spec=deepcopy(self.card)
        spec['requirements']=[dict(id='Q',label='Force',level='required',kind='manual',reason='Needs a gauge'),
                              dict(id='Z',label='Test',level='required',kind='unsupported')]
        motion=deepcopy(self.card['requirements'][3])
        motion['law'].update(kind='rotation',axis=[0,0,1],end=90,step=15)
        motion['budget']=2
        spec['requirements'].append(motion)
        rq.validate(spec)
        data=rq.assess(spec,self.ref,self.ref,self.ref)
        self.assertEqual(data['gate'],'unverified')
        self.assertEqual(data['required']['unverified'],3)

    def test_inputs(self):
        for k,change in [(0,dict(id='Y')),(0,dict(level='optional')),(0,dict(axis='P')),
                         (0,dict(limit={'lock':-1})),(0,dict(limit={'lock':True})),
                         (1,dict(limit=dict(min=10,max=1))),(2,dict(pair=['a','a'])),
                         (2,dict(min_mm=float('inf'))),(3,dict(budget=True)),(5,dict(target=False))]:
            spec=deepcopy(self.card)
            spec['requirements'][k].update(change)
            with self.subTest(change=change),self.assertRaises(rq.Unverified):
                rq.validate(spec)
        for rules in [[],[self.card['requirements'][-1]]]:
            with self.assertRaises(rq.Unverified):
                rq.validate(dict(self.card,requirements=rules))


if __name__=='__main__':
    if len(sys.argv)>1:
        fixture(Path(sys.argv[1]))
    else:
        unittest.main()

"""Synthetic STEP pair and negative cases, no CAD application required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import cadquery as cq
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/tools'))
import viewer as v


def sample(folder):
    folder.mkdir()
    part = cq.Workplane('XY').box(10,12,8).val()
    model = cq.Assembly(name='sample')
    model.add(part,name='slider')
    model.add(part.translate((16,0,0)),name='stop')
    source = folder/'assembly.step'
    model.export(str(source))
    cq.exporters.export(part.translate((2,0,0)),str(folder/'b.step'))
    raw = source.read_bytes()
    ids = {meta['name']:key for key,(meta,_) in v.io.step(raw).items()}
    x,y = ids['slider'],ids['stop']
    law=dict(kind='translation',moving=x,axis=[1,0,0],pivot=[0,0,0],start=0,end=8,step=2,resolution=.125)
    card=dict(sha256=v.digest(raw),title='Проверка хода',parts={x:dict(name='Ползунок'),y:dict(name='Упор')},
              steps=[dict(title='Основание',note='Неподвижный упор',ids=[y]),
                     dict(title='Узел',note='Добавлен ползунок',ids=[x])],
              moves=[dict(label='До упора',ids=[x,y],motion=law,min_mm=0,allow_touch=False,budget=128)],
              compare=dict(id=x,label='Тест · сдвиг 2 мм'))
    (folder/'scene.json').write_text(json.dumps(card,ensure_ascii=False,indent=2),encoding='utf8')
    return card


class Viewer(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/'test'
        self.card=sample(self.folder)
        self.src=self.folder/'assembly.step'
        self.b=self.folder/'b.step'

    def test_geometry(self):
        result=v.view(self.src,self.card,self.b)
        self.assertEqual(len(result['parts']),2)
        samples=result['moves'][0]['samples']
        self.assertAlmostEqual(samples[0]['gap_mm'],6)
        self.assertAlmostEqual(samples[-1]['volume_mm3'],192)
        self.assertIn('hit',samples[-1])
        self.assertAlmostEqual(result['diff']['stats']['symmetric_mm3'],384)
        self.assertTrue(v.view(self.b,{},self.b)['diff']['stats']['equal_within_tolerance'])

    def test_limits(self):
        move=self.card['moves'][0]
        move['budget']=2
        move['motion'].update(kind='rotation',axis=[0,0,1],end=90,step=15)
        result=v.view(self.src,self.card,self.b)['moves'][0]
        self.assertEqual(result['status'],'unverified')
        self.assertTrue(result['unresolved'])

    def test_invalid(self):
        for change in (dict(sha256='wrong'),dict(parts={'x':{}}),dict(steps=self.card['steps'][:1]),
                       dict(compare={'id':'unknown'}),dict(moves=[{}])):
            with self.assertRaises(v.sd.Unverified):
                v.view(self.src,dict(self.card,**change),self.b)
        with self.assertRaises(v.sd.Unverified):
            v.view(self.src,self.card,None)
        with self.assertRaises(v.sd.Unverified):
            json.loads('{"parts":1,"parts":2}',object_pairs_hook=v.unique)

    def test_offline(self):
        result=v.view(self.src,{},None)
        result['title']='</script><img src=x>'
        page=v.render(result)
        self.assertNotIn(result['title'],page)
        self.assertNotIn('<script src=',page)
        self.assertIn('three.js authors',page)
        self.assertNotIn('/*PAYLOAD*/',page)


if __name__=='__main__':
    if len(sys.argv)>1:
        sample(Path(sys.argv[1]))
    else:
        unittest.main()

"""Контур · каталог компонентов и параметрические узлы в STEP."""
import argparse
from collections import Counter
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cadquery as cq
import nodes
import proof_json
import requirements as rq
import stepdiff as sd
from stepdiff import require

CATALOG = HERE/'components.json'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())


def read_catalog():
    db = proof_json.load_object(CATALOG)
    require(db['schema']=='kontur.components/1' and db['units']=='mm' and
            db['recipes'].keys()==nodes.GENERATORS.keys(), 'Несогласованный каталог')
    used = set()
    for recipe in db['recipes'].values():
        for choices in recipe['slots'].values():
            require(choices and len(choices)==len(set(choices)) and
                    len({db['items'][k]['family'] for k in choices})==1, 'Неверная группа замен')
            used.update(choices)
    require(used==set(db['items']), 'Проверьте привязки компонентов')
    for item in db['items'].values():
        require(item['proof'] in db['proof'] and item['source'] and item['limit'] and item['mm']
                and (item['proof']=='model' or item['url'].startswith('https://')), 'Нет источника')
    return db


def for_card(db,card):
    if card.get("catalog_sha256")!="859493b14144da8c77f5f85064461b17047cef766a3a87581ad317ab4546184b":
        return db
    require(sha(CATALOG)=="e5265c55aca6ffb619f183e7040ab312f3013a38346430ebfdc4c934210df9fe", "Изменён каталог")
    old=dict(db,recipes={k:v for k,v in db['recipes'].items() if k!='embedded_hinge'})
    raw=(json.dumps(old,ensure_ascii=False,indent=2)+'\n').encode()
    require(hashlib.sha256(raw).hexdigest()==card['catalog_sha256'], "Изменён исходный каталог")
    return old


def template(db, name):
    require(isinstance(name,str) and name in db['recipes'], 'Нет такого узла')
    r = db['recipes'][name]
    return dict(schema='kontur.node/1',catalog_sha256=sha(CATALOG),recipe=name,
                select={k:v[0] for k,v in r['slots'].items()},params=r['params'].copy())


class Node:
    def __init__(self,db,card):
        original=for_card(db,card)
        base = template(original,card['recipe'])
        if original is not db:
            base['catalog_sha256']=card['catalog_sha256']
            db=original
        self.recipe = db['recipes'][card['recipe']]
        require(card.keys()==base.keys() and card['schema']==base['schema'] and
                card['catalog_sha256']==base['catalog_sha256'], 'Проверьте версию карты и SHA-256 каталога')
        sel,p = card['select'],card['params']
        require(isinstance(sel,dict) and sel.keys()==base['select'].keys() and
                all(val in self.recipe['slots'][k] for k,val in sel.items()), 'Несовместимая замена')
        require(isinstance(p,dict) and p.keys()==base['params'].keys(), 'Пропущен или добавлен параметр')
        for k,v in p.items():
            require(type(v) in (float,int) and abs(v)<=3000 and math.isfinite(v)
                    and (v>=.01 or k=='offset'), 'Недопустимый размер '+k)
        self.items = {k:dict(db['items'][v],sku=v,level=db['proof'][db['items'][v]['proof']])
                      for k,v in sel.items()}
        self.shapes,self.style,self.slots,self.metrics = {},{},{},{}
        self.extra = None
        self.rules = []
        self.gaps = set()
        self.rule('inventory','Состав и количество')
        nodes.GENERATORS[card['recipe']](self,**p)
        for a,b in combinations(self.shapes,2):
            if frozenset((a,b)) not in self.gaps:
                self.rule('no_overlap',self.pair_title(a,b),pair=[a,b])
        for key in self.shapes:
            self.rule('form','Форма и положение · '+self.style[key]['name'],part=key)
        self.rule('manual','Испытание на образце',level='wish',reason=self.recipe['manual'])

    def dim(self,slot):
        return self.items[slot]['mm']

    def add(self,key,shape,name,color,offset,slot=None):
        require(key not in self.shapes and len(shape.Solids())==1 and shape.isValid()
                and shape.Volume()>0,'Недопустимое тело '+key)
        self.shapes[key] = shape.Solids()[0]
        self.style[key] = dict(name=name,color=color,offset=list(offset),
                               group='Детали узла' if slot is None else 'Компоненты')
        if slot:
            self.slots[key] = slot

    def rule(self,kind,label,level='required',**kw):
        self.rules.append(dict(id=f'N{len(self.rules)+1:02}',kind=kind,label=label,level=level,**kw))

    def pair_title(self,a,b):
        return self.style[a]['name']+' / '+self.style[b]['name']

    def gap(self,a,b,mm):
        self.gaps.add(frozenset((a,b)))
        self.rule('gap',self.pair_title(a,b),pair=[a,b],min_mm=round(mm-.001,8))

    def travel(self,a,b,title,axis,end,rotation=False):
        step=end/16
        law=dict(kind='rotation' if rotation else 'translation',axis=axis,pivot=[0,0,0],
                 start=0,end=end,step=step,resolution=step/128)
        self.rule('travel',title,pair=[a,b],min_mm=.05,law=law,budget=512)

    def metadata(self,card):
        counts=Counter(self.slots.values())
        # Three guide envelopes describe one side of a pair.
        bom=[dict(row,quantity=1 if key=='guide' else counts[key],
                  unit='сторона пары' if key=='guide' else 'шт.',
                  parts=[k for k,s in self.slots.items() if s==key])
             for key,row in self.items.items()]
        return dict(version=rq.VERSION,card=card,origin=self.recipe['origin'],metrics_mm=self.metrics,
                    physical='unverified',manual=self.recipe['manual'],bom=bom,
                    custom=[k for k in self.shapes if k not in self.slots])

    def export(self,file):
        assembly = cq.Assembly(name='kontur')
        for key,body in self.shapes.items():
            assembly.add(body,name=key)
        assembly.export(str(file))
        rows = rq.viewer.io.step(file.read_bytes())
        require(Counter(meta['name'] for meta,_ in rows.values())==Counter(self.shapes.keys()),
                'STEP изменил состав или имена')
        for meta,solids in rows.values():
            key=meta['name']
            require(len(solids)==1 and sd.differences(self.shapes[key],solids[0])[0]['equal_within_tolerance'],
                    'При экспорте изменилась форма '+key)


def generate(db,card,out):
    require(not out.exists(), 'Нужен новый каталог')
    node = Node(db,card)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)
        step = folder/'assembly.step'
        node.export(step)
        info = node.metadata(card)
        info['step_sha256'] = sha(step)
        rules = folder/'requirements.json'
        write(rules,dict(schema='kontur.requirements/1',title=node.recipe['title'],
                         note='Номинальная геометрия, мм. Форма закреплена по первой сборке. '+info['manual'],
                         reference_sha256=sha(step),parts=node.style,requirements=node.rules))
        args = argparse.Namespace(step=step,reference=step,card=rules,expect_card=sha(rules),
                                  previous=None,out=folder/'result')
        code,result = rq.execute(args,library=info)
        target = args.out
        step.rename(target/step.name)
        rules.rename(target/rules.name)
        write(target/'node.json',card)
        write(target/'bom.json',info)
        if node.extra:
            write(target/'insert_joint.json',node.extra)
        target.rename(out)
    return code,dict(result,page=str(out/'index.html'),recipe=card['recipe'],physical='unverified')


def run(args):
    db = read_catalog()
    if args.list:
        require(not args.out and args.expect_card is None, 'Укажите только --list')
        return 0,dict(catalog_sha256=sha(CATALOG),**db)
    if args.template:
        require(not args.out and args.expect_card is None, 'Шаблон возвращается в JSON')
        return 0,dict(card=template(db,args.template))
    require(args.out,'Укажите --out')
    if args.card:
        raw = args.card.read_bytes()
        require(args.expect_card is None or hashlib.sha256(raw).hexdigest()==args.expect_card,'Изменена карта узла')
        card = json.loads(raw.decode('utf-8-sig'),object_pairs_hook=proof_json.unique,
                          parse_float=proof_json.finite,parse_constant=proof_json.finite)
        require(isinstance(card,dict),'Нужен объект карты')
    else:
        require(args.expect_card is None,'Для проверки хеша нужна карта')
        card = template(db,args.recipe)
    return generate(db,card,args.out)


class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise sd.Unverified(message)


def main():
    parser = Parser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--list',action='store_true',help='Каталог и допустимые замены')
    modes.add_argument('--template',metavar='NAME',help='Получить карту образца')
    modes.add_argument('--recipe',metavar='NAME',help='Построить образец')
    modes.add_argument('--card',type=Path,help='Карта узла')
    parser.add_argument('--expect-card',help='SHA-256 входной карты')
    parser.add_argument('--out',type=Path)
    try:
        code,result = run(parser.parse_args())
    except (ValueError,TypeError,KeyError,OverflowError,FileNotFoundError) as exc:
        code,result = 2,dict(reason=str(exc)[:360])
    except Exception as exc:
        code,result = 3,dict(reason=str(exc)[:360])
    print(json.dumps(dict(code=code,decision=['pass','finding','unverified','error'][code],**result)))
    return code


if __name__=='__main__':
    sys.exit(main())

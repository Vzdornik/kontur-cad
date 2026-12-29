"""Recheck STEP revisions against one pinned design brief and generate the interactive viewer."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engineering import number, read_json
import motion
import proof_json
import viewer
import features
from numeric_limits import inside
from stepdiff import Unverified, require

VERSION = '1.13.0'
BASE = {'id','label','level','kind'}
FIELDS = {
    **features.FIELDS,
    'group_travel': (viewer.groups.FIELDS-{'motion'})|{'law'},
    'form': {'part'}, 'no_overlap': {'pair'},
    'size': {'part','axis','limit'}, 'position': {'part','axis','limit'},
    'volume': {'part','limit'}, 'count': {'part','target'}, 'inventory': set(),
    'gap': {'pair','min_mm'}, 'travel': {'pair','min_mm','law','budget'},
    'manual': {'reason'}
}
UNITS = dict(group_travel='мм',form='мм³', no_overlap='мм',size='мм',position='мм',volume='мм³',count='шт.',inventory='комп.',gap='мм',travel='мм')


UNITS.update({k:'мм' for k in features.FIELDS})


def valid_string(value):
    return isinstance(value,str) and 0 < len(value.strip()) <= 500


def validate(card):
    fields = {'schema','title','reference_sha256','requirements'}
    require(fields <= set(card) <= fields|{'parts','note'}, 'Проверьте поля карты')
    require(card['schema']=='kontur.requirements/1' and valid_string(card['title'])
            and valid_string(card.get('note','STEP')) and isinstance(card['reference_sha256'],str)
            and re.fullmatch('[a-f0-9]{64}',card['reference_sha256']), 'Неверная версия или эталон')
    styles = card.get('parts',{})
    require(isinstance(styles,dict) and all(valid_string(k) and isinstance(v,dict) and
            set(v)<={'name','group','color','offset'} for k,v in styles.items()), 'Описание деталей')
    rules = card['requirements']
    require(isinstance(rules,list) and rules, 'Пустая карта')
    seen=set()
    for r in rules:
        require(isinstance(r,dict) and BASE<=set(r) and all(valid_string(r[k]) for k in BASE)
                and r['level'] in ('required','wish') and re.fullmatch('[A-Za-z0-9._-]{1,48}',r['id'])
                and r['id'] not in seen, 'Неверные поля или повтор id требования')
        seen.add(r['id'])
        kind=r['kind']
        if kind not in FIELDS:
            continue  # preserve unsupported checks as unresolved
        allowed=BASE|FIELDS[kind]
        if kind=='group_travel' and 'require_all' in r:
            allowed=allowed|{'require_all'}
        require(set(r)==allowed, 'Некорректные поля '+r['id'])
        if 'part' in r:
            require(valid_string(r['part']),'Нужно имя STEP')
        if kind in features.FIELDS:
            features.validate(r)
        if 'axis' in r:
            require(r['axis'] in ('X','Y','Z'),'Ось X, Y или Z')
        if 'limit' in r:
            lim=r['limit']
            require(isinstance(lim,dict) and set(lim) in
                    ({'lock'},{'min'},{'max'},{'min','max'},{'value','tol'})
                    and all(number(v) for v in lim.values()) and lim.get('lock',0)>=0
                    and lim.get('tol',0)>=0 and lim.get('min',-math.inf)<=lim.get('max',math.inf),
                    'Проверьте допуск '+r['id'])
        if 'pair' in r:
            require(isinstance(r['pair'],list) and len(r['pair'])==2 and all(map(valid_string,r['pair']))
                    and len(set(r['pair']))==2 and (kind=='no_overlap' or number(r['min_mm']) and r['min_mm']>=0),
                    'Проверьте пару и зазор')
        if kind=='travel':
            require(type(r['budget']) is int and 2<=r['budget']<=4096 and isinstance(r['law'],dict)
                    and r['law'].get('start')==0 and set(r['law'])=={'kind','axis','pivot','start','end','step','resolution'},
                    'Проверьте закон движения')
            motion.validate_single(dict(name=r['id'],parts={n:dict(origin=[0,0,0],step=n) for n in r['pair']},
                motion=dict(r['law'],moving=r['pair'][0]),pairs=[dict(ids=r['pair'],min_mm=r['min_mm'],allow_touch=False)]))
        if kind=='group_travel':
            viewer.groups.validate(dict({k:r[k] for k in viewer.groups.FIELDS-{'motion'}},motion=r['law'],label=r['label'],require_all=r.get('require_all',False)))
        if kind=='count':
            require(type(r['target']) is int and r['target']>=0,'Нужно целое количество')
        if kind=='manual':
            require(valid_string(r['reason']),'Нужна причина ручной проверки')
    require(any(r['level']=='required' for r in rules),'Нет обязательных требований')


class Model:
    def __init__(self,file,raw):
        self.file=file
        self.sha=viewer.digest(raw)
        self.rows=viewer.io.step(raw)
        self.names={key:meta['name'] for key,(meta,_) in self.rows.items()}
        self.counts=Counter(self.names.values())
        self.bodies={key:viewer.shape_of(solids) for key,(_,solids) in self.rows.items()}
        self.boxes={key:viewer.io.exact_box(body).tolist() for key,body in self.bodies.items()}
        self.moves=[]

    def unique(self,name):
        matches=[k for k,n in self.names.items() if n==name]
        require(len(matches)==1, f'{name} · найдено {len(matches)} вхождений, нужно одно')
        return matches[0]

    def value(self,r,key):
        if r['kind']=='volume':
            return sum(s.Volume() for s in self.rows[key][1])
        i='XYZ'.index(r['axis'])
        a,b=self.boxes[key][i::3]
        return b-a if r['kind']=='size' else (a+b)/2


def check(r,model,ref):
    kind=r['kind']
    result=dict(status='unverified',unit=UNITS.get(kind,''),ids=[],value=None)
    def finish(ok,actual,**details):
        require(number(actual),'Нет конечного результата')
        return dict(result,status='pass' if ok else 'fail',value=actual,**details)
    try:
        if kind not in FIELDS:
            raise Unverified('Нет обработчика для '+kind)
        if kind in features.FIELDS:
            return features.check(r,model,ref,result)
        if kind=='manual':
            raise Unverified(r['reason'])
        if kind=='inventory':
            require('' not in model.counts and '' not in ref.counts,'Есть компоненты без имён')
            missing,extra=ref.counts-model.counts,model.counts-ref.counts
            result['ids']=[k for k,n in model.names.items() if n in extra]
            return finish(not missing and not extra,len(model.rows),missing=dict(missing),extra=dict(extra),
                          expected=len(ref.rows))
        if kind=='count':
            keys=[k for k,n in model.names.items() if n==r['part']]
            result['ids']=keys
            return finish(len(keys)==r['target'],len(keys),expected=r['target'])
        if kind=='form':
            key=model.unique(r['part'])
            result['ids']=[key]
            baseline=ref.unique(r['part'])
            stats,_=viewer.sd.differences(ref.bodies[baseline],model.bodies[key])
            return finish(stats['equal_within_tolerance'],stats['symmetric_mm3'])
        if 'limit' in r:
            key=model.unique(r['part'])
            result['ids']=[key]
            actual=model.value(r,key)
            lim=r['limit']
            if 'lock' in lim:
                x=ref.value(r,ref.unique(r['part']))
                require(number(x),'Нет измерения эталона')
                return finish(inside(actual,center=x,tolerance=lim['lock']),actual,expected=x,tol=lim['lock'],delta=actual-x)
            if 'value' in lim:
                return finish(inside(actual,center=lim['value'],tolerance=lim['tol']),actual,expected=lim['value'],
                              tol=lim['tol'],delta=actual-lim['value'])
            return finish(inside(actual,low=lim.get('min'),high=lim.get('max')),actual)
        if kind=='group_travel':
            spec=viewer.groups.specification(r,model.unique)
            ids=spec['moving']+spec['fixed']
        else:
            ids=[model.unique(n) for n in r['pair']]
        result['ids']=ids
        pair=dict(ids=ids,min_mm=r.get('min_mm',0),allow_touch=kind=='no_overlap')
        if kind in ('gap','no_overlap'):
            hit=motion.measure(*(model.bodies[k] for k in ids),pair,motion.phases.GAP_ROUNDOFF_MM)
            return finish(not hit['bad'],hit['gap_mm'],contact=hit['kind'],intersection=hit['volume_mm3'])
        if kind=='travel':
            spec=dict(**pair,label=r['label'],motion=dict(r['law'],moving=ids[0]),budget=r['budget'])
        data=viewer.check_motion(spec,model.bodies)
        model.moves.append(data)
        rows=data['samples']
        require(all(number(s['gap_mm']) and number(s['volume_mm3']) for s in rows),'Неверный отсчёт')
        bad=next((i for i,s in enumerate(rows) if s['bad']),None)
        value=min(s['gap_mm'] for s in rows)
        result.update(move=len(model.moves)-1,first_bad=bad,samples=len(rows),unresolved=len(data['unresolved']),
                      first_q=None if bad is None else rows[bad]['q'],value=value,
                      intersection=max(s['volume_mm3'] for s in rows))
        if kind=='group_travel':
            result.update(coverage=data['coverage'],outside=[model.names[i] for i in data['outside']])
            if bad is None and spec['require_all'] and data['outside']:
                raise Unverified('Вне проверки остались детали: '+', '.join(result['outside']))
        if bad is None and (data['unresolved'] or data['status']!='clear_samples'):
            raise Unverified('Недостаточно отсчётов для вывода по карте')
        return finish(bad is None,value)
    except (Unverified,RuntimeError,ArithmeticError) as exc:
        return dict(result,reason=str(exc)[:280] or 'Сбой измерения')


def change(previous,current):
    if previous==current:
        return 'persistent' if current=='fail' else 'same'
    if current=='unverified':
        return 'lost'
    if previous=='unverified':
        return 'confirmed' if current=='pass' else 'detected'
    return 'new' if current=='fail' else 'fixed'


def assess(card,ref,previous,current):
    results=[]
    for rule in card['requirements']:
        before=check(rule,previous,ref)
        now=before if previous is current else check(rule,current,ref)
        results.append(dict(rule=rule,before=before,now=now,change=change(before['status'],now['status'])))
    def summary(field,level):
        counts=Counter(r[field]['status'] for r in results if r['rule']['level']==level)
        return {k:counts[k] for k in ('pass','fail','unverified')}
    def gate(field):
        totals=summary(field,'required')
        return 'fail' if totals['fail'] else 'unverified' if totals['unverified'] else 'pass'
    return dict(checks=results,gate=gate('now'),previous_gate=gate('before'),
                required=summary('now','required'),wish=summary('now','wish'),
                changes=dict(Counter(r['change'] for r in results)))


def execute(args,library=None):
    require(not args.out.exists(),'Нужен новый каталог')
    raw=args.card.read_bytes()
    pin=viewer.digest(raw)
    require(args.expect_card is None or pin==args.expect_card,'Изменена карта требований')
    card=read_json(raw)
    require(isinstance(card,dict),'Нужен объект карты')
    validate(card)
    cache={}
    def load(file,expected=None):
        data=file.read_bytes()
        sha=viewer.digest(data)
        require(expected is None or expected==sha,'Неверный эталон STEP')
        if sha not in cache:
            cache[sha]=Model(file,data)
        return cache[sha]
    ref=load(args.reference,card['reference_sha256'])
    current=load(args.step)
    previous=load(args.previous) if args.previous else ref
    audit=assess(card,ref,previous,current)
    audit.update(card_sha256=pin,reference=dict(file=args.reference.name,sha256=ref.sha),
                 previous=dict(file=(args.previous or args.reference).name,sha256=previous.sha),
                 note=card.get('note',''),engine=VERSION)
    attrs={k:card['parts'][n] for k,n in current.names.items() if n in card.get('parts',{})}
    meta=dict(title=card['title'],subtitle='Контроль требований',parts=attrs,sha256=current.sha)
    data=viewer.scene(args.step,current.sha,current.rows,meta,None)
    # The highlighted links use current IDs. Never reuse IDs to join different STEP trees.
    outlines={}
    for link in audit['checks']:
        old=link['before']=dict(link['before'])
        if 'move' in old:
            old['previous_move']=old.pop('move')
        if link['rule']['kind'] in ('size','position','volume','gap','travel','form','no_overlap','group_travel',*features.FIELDS) and old['ids'] and len(old['ids'])==len(link['now']['ids']):
            for key,prior in zip(link['now']['ids'],old['ids'],strict=True):
                require(current.names[key]==previous.names[prior],'Ошибка сопоставления редакций')
                if key not in outlines:
                    outlines[key]=dict(previous_id=prior,mesh=viewer.mesh(previous.rows[prior][1]))
    audit['outlines']=outlines
    audit['previous_moves']=[dict({k:v for k,v in m.items() if k!='samples'},samples=[{k:v for k,v in s.items() if k!='hit'}
                              for s in m['samples']]) for m in previous.moves]
    data.update(audit=audit,moves=current.moves)
    if library is not None:
        data.update(library=library,subtitle='Библиотека узлов · мм')
    code={'pass':0,'fail':1,'unverified':2}[audit['gate']]
    viewer.write_view(data,args.out,code,'requirements')
    return code,dict(page=str(args.out/'index.html'),card_sha256=pin,sha256=current.sha,
                     gate=audit['gate'],required=audit['required'],wish=audit['wish'],changes=audit['changes'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',type=Path)
    parser.add_argument('--card',required=True,type=Path)
    parser.add_argument('--reference',required=True,type=Path)
    parser.add_argument('--previous',type=Path)
    parser.add_argument('--expect-card',help='Approved SHA-256 of requirements JSON')
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    try:
        code,result=execute(args)
    except (Unverified,KeyError,ValueError,TypeError,OSError,RuntimeError,OverflowError) as error:
        code,result=2,dict(reason=str(error)[:350])
    except Exception as error:
        code,result=3,dict(reason=str(error)[:350])
    print(json.dumps(dict(code=code,decision=['pass','finding','unverified','error'][code],**result)))
    return code


if __name__=='__main__':
    sys.exit(main())

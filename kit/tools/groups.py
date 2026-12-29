"""One rigid transform on a common, explicit grid. No interpolation of pair results."""
import itertools
import math
import motion
import stepdiff as sd
from stepdiff import require

FIELDS={'moving','fixed','motion','min_mm','allow_touch','budget','overrides'}


def members(names):
    return isinstance(names,list) and names and all(isinstance(n,str) and 0<len(n.strip())<=500 for n in names)


def limits(r):
    require(motion.number(r['min_mm']) and r['min_mm']>=0 and type(r['allow_touch']) is bool
            and not (r['min_mm'] and r['allow_touch']), 'Неверное условие зазора')


def validate(spec):
    require(isinstance(spec,dict) and set(spec) in (FIELDS|{'label'}, FIELDS|{'label','require_all'}) and isinstance(spec['label'],str)
            and 0<len(spec['label'].strip())<=500,'Проверьте поля группового движения')
    require(type(spec.get('require_all',False)) is bool,'require_all должен быть логическим')
    a,b=spec['moving'],spec['fixed']
    require(members(a) and members(b) and len(set(a+b))==len(a)+len(b),
            'Группы должны быть непустыми, без повторов и общих участников')
    m=spec['motion']
    require(isinstance(m,dict) and set(m)=={'kind','axis','pivot','start','end','step'}
            and m['kind'] in ('rotation','translation') and motion.vector(m['pivot'])
            and motion.vector(m['axis']) and 1e-10<=math.hypot(*m['axis'])<=1e10
            and all(motion.number(m[k]) for k in ('start','end','step'))
            and m['start']==0 and 1e-6<=abs(m['end'])<=1e6 and 1e-6<=m['step']<=abs(m['end']),
            'Проверьте закон движения группы от нулевой позы')
    count=math.ceil(abs(m['end'])/m['step']-1e-10)
    require(type(spec['budget']) is int and count+1<=spec['budget']<=4096 and
            len(a)*len(b)*(count+1)<=50000,'Превышен бюджет положений или 50 000 измерений пар')
    limits(spec)
    require(isinstance(spec['overrides'],list),'Нужен список особых условий')
    seen=set()
    for r in spec['overrides']:
        require(isinstance(r,dict) and {'ids','min_mm','allow_touch'}<=set(r)<=
                {'ids','min_mm','allow_touch','contact_at'} and members(r['ids']) and len(r['ids'])==2
                and r['ids'][0] in a and r['ids'][1] in b and tuple(r['ids']) not in seen,
                'Нужна уникальная пара из подвижной и неподвижной групп')
        limits(r)
        ends=r.get('contact_at',[])
        require(isinstance(ends,list) and all(t in ('start','end') for t in ends)
                and len(set(ends))==len(ends) and (not ends or (r['min_mm']==0 and not r['allow_touch'])),
                'Для требуемого контакта задайте min_mm=0, allow_touch=false и границы start или end')
        seen.add(tuple(r['ids']))
    return count


def specification(rule,lookup):
    def ids(values):
        return [lookup(n) for n in values]
    return dict(label=rule['label'],require_all=rule.get('require_all',False),moving=ids(rule['moving']),fixed=ids(rule['fixed']),
                motion=rule['law'],min_mm=rule['min_mm'],allow_touch=rule['allow_touch'],
                budget=rule['budget'],overrides=[dict(r,ids=ids(r['ids'])) for r in rule['overrides']])


def check(spec,bodies,mesh):
    count=validate(spec)
    moving,fixed=spec['moving'],spec['fixed']
    require(set(moving+fixed)<=bodies.keys(),'Неизвестный участник группы')
    law=spec['motion']
    overrides={tuple(r['ids']):r for r in spec['overrides']}
    pairs=[]
    for a,b in itertools.product(moving,fixed):
        r=overrides.get((a,b),spec)
        pairs.append(dict(ids=[a,b],min_mm=r['min_mm'],allow_touch=r['allow_touch'],
                          contact_at=r.get('contact_at',[])))
    samples=[]
    for i in range(count+1):
        q=law['end'] if i==count else i*math.copysign(law['step'],law['end'])
        endpoint='start' if i==0 else 'end' if i==count else None
        world={k:motion.move(bodies[k],law,q) if q else bodies[k] for k in moving}
        rows,overlaps=[],[]
        for pair in pairs:
            a,b=pair['ids']
            hit=motion.measure(world[a],bodies[b],pair,motion.phases.GAP_ROUNDOFF_MM)
            require(all(motion.number(hit[k]) and hit[k]>=0 for k in ('gap_mm','volume_mm3')),
                    'Не удалось измерить пару')
            if endpoint in pair['contact_at']:
                hit['bad']=hit['kind']!='touch'
                if hit['kind']=='free':
                    hit['kind']='missing_contact'
            if hit['volume_mm3']>0:
                pieces,info=sd.boolean(world[a],bodies[b],sd.BRepAlgoAPI_Common)
                require(pieces and abs(hit['volume_mm3']-info['volume_mm3'])<sd.TOL,
                        'Пересечение не подтверждено')
                overlaps.extend(pieces)
            rows.append(hit)
        # A legal touch must not mask a violation on a different pair.
        worst=min(range(len(rows)),key=lambda j:(not rows[j]['bad'],-rows[j]['volume_mm3'],rows[j]['gap_mm']))
        focus=rows[worst]
        sample=dict(q=q,pair=worst,bad=focus['bad'],kind=focus['kind'],closest_mm=focus['closest_mm'],
                    gap_mm=min(v['gap_mm'] for v in rows),
                    volume_mm3=math.fsum(v['volume_mm3'] for v in rows),
                    pairs=[{k:v for k,v in hit.items() if k!='closest_mm'} for hit in rows])
        if overlaps:
            sample['hit']=mesh(overlaps)
        samples.append(sample)
    outside=sorted(set(bodies)-set(moving+fixed))
    missing=bool(outside and spec.get('require_all'))
    coverage=dict(included=len(moving)+len(fixed),total=len(bodies),cross_pairs=len(pairs),
                  measurements=len(pairs)*len(samples),all_included=not outside)
    status='violation' if any(r['bad'] for r in samples) else 'unverified' if missing else 'clear_samples'
    return dict(**spec,ids=moving+fixed,pairs=pairs,samples=samples,coverage=coverage,
                outside=outside,unresolved=[],continuous_proof=False,status=status)

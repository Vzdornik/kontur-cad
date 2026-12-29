"""Offline engineering viewer. Geometry comes from STEP, never from a screenshot."""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
import cadquery as cq
from OCP.BRepMesh import BRepMesh_IncrementalMesh
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import motion
import groups
import product_io as io
import stepdiff as sd
from stepdiff import require

VERSION = '1.9.2'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique(pairs):
    require(len(pairs) == len(dict(pairs)), 'Повтор ключа в карте')
    return dict(pairs)


def text(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 500, 'Проверьте подпись')
    return value


def mesh(solids):
    # Tessellate a copy so display precision cannot change later kernel checks.
    vert, idx = [], []
    for solid in solids:
        shape = solid.copy()
        BRepMesh_IncrementalMesh(shape.wrapped, .055, False, .24, False)
        points, triangles = shape.tessellate(.055, .24)
        require(points and triangles, 'Не удалось построить сетку')
        idx.append(np.array(triangles, dtype='<u4') + len(vert))
        vert.extend(p.toTuple() for p in points)
    points = np.array(vert, dtype='<f4')
    require(np.isfinite(points).all(), 'Ошибка координат')
    return [base64.b64encode(arr.tobytes()).decode('ascii') for arr in
            (points, np.concatenate(idx).astype('<u4'))]


def shape_of(solids):
    return solids[0] if len(solids) == 1 else cq.Compound.makeCompound(solids)


def geometry(solids):
    body = shape_of(solids)
    return dict(box=io.exact_box(body).tolist(), volume=sum(s.Volume() for s in solids),
                solids=len(solids), mesh=mesh(solids))


def check_motion(spec, bodies):
    if isinstance(spec,dict) and 'moving' in spec:
        return groups.check(spec,bodies,mesh)
    require(isinstance(spec,dict) and set(spec) == {'label','ids','motion','min_mm','allow_touch','budget'},
            'Нужны label, ids, motion, min_mm, allow_touch, budget')
    ids, law, budget = spec['ids'], spec['motion'], spec['budget']
    require(isinstance(ids,list) and len(ids)==len(set(ids))==2 and all(k in bodies for k in ids)
            and law['moving'] in ids and type(budget) is int and 2 <= budget <= 4096,
            'Выберите два компонента и допустимый бюджет')
    rule = dict(ids=ids, min_mm=spec['min_mm'], allow_touch=spec['allow_touch'])
    motion.validate_single(dict(name=text(spec['label']), parts={k:dict(step=k, origin=[0,0,0]) for k in ids},
                                motion=law, pairs=[rule]))
    moving = law['moving']
    fixed = next(k for k in ids if k != moving)
    intervals = []
    result = motion.inspect_pair(bodies, rule, law, budget, intervals, motion.phases.GAP_ROUNDOFF_MM)
    samples = result['samples']
    require(samples, 'Нет измерений')
    for s in samples:
        if s['volume_mm3'] > 0:
            world = motion.move(bodies[moving], law, s['q'])
            overlap, info = sd.boolean(world, bodies[fixed], sd.BRepAlgoAPI_Common)
            require(abs(info['volume_mm3']-s['volume_mm3']) < sd.TOL and overlap,
                    'Объём пересечения не подтверждён')
            s['hit'] = mesh(overlap)
    return dict(**spec, samples=samples, unresolved=result['unresolved'],
                status=result['status'], continuous_proof=False)


def compare(file, solids, name, key):
    raw = file.read_bytes()
    other = [s for _, row in io.step(raw).values() for s in row]
    stats, changes = sd.differences(shape_of(solids), shape_of(other))
    result = dict(name=name, file=file.name, sha256=digest(raw), target=key,
                  a=geometry(solids), b=geometry(other), stats=stats)
    for k, group in changes.items():
        if group:
            result[k] = mesh(group)
    return result


def view(source, card, other):
    raw = source.read_bytes()
    return scene(source,digest(raw),io.step(raw),card,other)


def scene(source,sha,rows,card,other):
    require(isinstance(card,dict) and set(card) <= {'sha256','title','parts','moves','steps','compare','subtitle','start_motion'},
            'Неизвестный параметр карты')
    require(not card or card.get('sha256') == sha, 'Карта относится к другому STEP. Сверьте SHA-256')
    ids = set(rows)
    parts = card.get('parts',{})
    require(isinstance(parts,dict) and set(parts) <= ids, 'Неизвестный компонент в карте')
    bodies, items = {}, []
    for key, (meta, solids) in rows.items():
        opt = parts.get(key,{})
        require(isinstance(opt,dict) and set(opt) <= {'name','color','group','offset'}, 'Неизвестное поле компонента')
        color = opt.get('color',['#d3d5d1','#96b3bc','#646f78','#c1ccab'][len(items)%4])
        require(isinstance(color,str) and re.fullmatch('#[0-9a-fA-F]{6}', color), 'Цвет #RRGGBB')
        if 'offset' in opt:
            require(motion.vector(opt['offset']), 'Проверьте вектор разноса')
        bodies[key] = shape_of(solids)
        items.append(dict(id=key, source=meta['name'], name=text(opt.get('name',meta['name'] or key)),
                          group=text(opt.get('group','Компоненты')), color=color,
                          offset=opt.get('offset'), **geometry(solids)))
    result = dict(version=VERSION, title=text(card.get('title',source.stem)), file=source.name,
                  subtitle=text(card.get('subtitle','STEP · мм')), sha256=sha,
                  parts=items, steps=card.get('steps',[]), moves=[])
    require(isinstance(result['steps'],list) and isinstance(card.get('moves',[]),list),'Нужны списки')
    for step in result['steps']:
        require(isinstance(step,dict) and set(step)=={'title','note','ids'} and text(step['title']) and text(step['note'])
                and isinstance(step['ids'],list) and step['ids'] and set(step['ids'])<=ids,
                'Проверьте состав этапа')
    if result['steps']:
        sequence = [key for stage in result['steps'] for key in stage['ids']]
        require(len(sequence)==len(ids) and set(sequence)==ids, 'Каждый компонент нужен в одном этапе')
    for spec in card.get('moves',[]):
        result['moves'].append(check_motion(spec, bodies))
    if 'start_motion' in card:
        index=card['start_motion']
        require(type(index) is int and 0<=index<len(result['moves']), 'Нет выбранного движения')
        result['start_motion']=index
    if other:
        spec = card.get('compare',{})
        require(isinstance(spec,dict), 'Проверьте compare')
        key = spec.get('id')
        require(set(spec) <= {'id','label','sha256'} and (key is None or key in ids), 'Проверьте объект сравнения')
        solids = rows[key][1] if key else [s for _, group in rows.values() for s in group]
        result['diff'] = compare(other,solids,text(spec.get('label',other.stem)),key)
        if 'sha256' in spec:
            require(result['diff']['sha256']==spec['sha256'], 'Другая редакция B')
    else:
        require('compare' not in card,'Укажите --compare')
    return result


def render(result):
    vendor = HERE/'viewer'
    data = json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    lib = (vendor/'three.min.js').read_text('utf8')
    notice = (vendor/'LICENSE.txt').read_text('utf8')
    return (vendor/'index.html').read_text('utf8').replace('{{VERSION}}',VERSION).replace('/*ENGINE*/','/*'+notice+'*/\n'+lib).replace(
        '/*APP*/',(vendor/'app.js').read_text('utf8')).replace('/*PAYLOAD*/',data)


def run(args):
    card = {} if args.card is None else json.loads(args.card.read_bytes(),object_pairs_hook=unique)
    require(not args.out.exists(), 'Нужен новый каталог')
    data = view(args.step,card,args.compare)
    checks = data['moves']
    # Keep findings visible even when another region has unresolved intervals.
    code = 2 if any(m['unresolved'] or m['status']=='unverified' for m in checks) else 0
    if any(s['bad'] for m in checks for s in m['samples']) or (
            'diff' in data and not data['diff']['stats']['equal_within_tolerance']):
        code = 1
    write_view(data,args.out,code,'viewer')
    return code, dict(page=str(args.out/'index.html'),parts=len(data['parts']),moves=len(checks),
                      sha256=data['sha256'])


def write_view(data,out,code,scope):
    page = render(data)
    out.mkdir(parents=True,exist_ok=False)
    (out/'index.html').write_bytes(page.encode())
    def clean(value):
        if isinstance(value,dict):
            return {k:v if k in ('missing','extra') else clean(v) for k,v in value.items() if k not in ('mesh','hit') and
                    not (k in ('added','removed') and isinstance(v,list))}
        if isinstance(value,list):
            return [clean(v) for v in value]
        return value
    slim = clean(data)
    slim.update(code=code, decision=['pass','finding','unverified'][code], scope=scope)
    (out/'report.json').write_bytes((json.dumps(slim,ensure_ascii=False,indent=2)+'\n').encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',type=Path)
    parser.add_argument('--card',type=Path)
    parser.add_argument('--compare',type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args = parser.parse_args()
    try:
        code, result = run(args)
    except (sd.Unverified, KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        code, result = 2,dict(reason=str(exc)[:480])
    except Exception as exc:
        code, result = 3,dict(reason=str(exc)[:480])
    print(json.dumps(dict(code=code,decision=['pass','finding','unverified','error'][code],**result)))
    return code


if __name__ == '__main__':
    sys.exit(main())

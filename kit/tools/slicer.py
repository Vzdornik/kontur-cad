"""Проверить структуру проекта 3MF и показать реальные слои без запуска принтера."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import io
import zipfile
from collections import Counter
import math
sys.path.insert(0,str(Path(__file__).resolve().parent))
import print_job
from path_reader import Reader

VERSION='1.13.0'
FAMILIES=['wall','fill','bridge','support','aux','unknown']


def summary(parsed):
    strokes=parsed.pop('segments')
    roles=Counter()
    objects={}
    frames=[[] for x in parsed['layers']]
    bounds=[math.inf,math.inf,-math.inf,-math.inf]
    volume=length=0.
    missing=0
    for s in strokes:
        obj=s.get('object','')
        oid=objects.setdefault(obj,len(objects))
        key=s['family']
        roles[key]+=1
        length+=math.dist(s['start'],s['end'])
        volume+=s['feed_e']
        missing+=int(not s['width_mm'] or not s['height_mm'] or key=='unknown')
        for x,y in (s['start'],s['end']):
            bounds=[min(bounds[0],x),min(bounds[1],y),max(bounds[2],x),max(bounds[3],y)]
        frames[s['layer']-1].extend([*(round(x,5) for x in s['start']+s['end']),s['width_mm'] or 0,
                                    FAMILIES.index(key),s['line'],oid])
    parsed.update(roles=dict(roles),objects=list(objects),xy_centers_mm=bounds if strokes else None,
                  path_mm=length,feed_e=volume,missing_attributes=missing)
    if missing:
        parsed['issues'].append(dict(line=0,reason=f'Не хватает роли, высоты или ширины у {missing} отрезков'))
    return frames


def analyse(raw,plate=None):
    info=dict(version=VERSION,scope='slicer_inventory',sha256=hashlib.sha256(raw).hexdigest(),
              project=None,selected=None,issues=[],layers=[],physical_verified=False)
    frames=[]
    try:
        if zipfile.is_zipfile(io.BytesIO(raw)):
            info['project']=print_job.project(raw)
        body,selected=print_job.select(raw,plate)
        info['selected']=selected
        parsed=Reader().parse(body.decode('utf-8-sig').splitlines())
        frames=summary(parsed)
        info.update(parsed)
    except (ValueError,KeyError,UnicodeError,zipfile.BadZipFile,print_job.ET.ParseError) as e:
        info['issues'].append(dict(line=0,reason=str(e)[:250]))
    code=2 if info['issues'] or not info.get('parse_complete') else 0
    info.update(code=code,decision='unverified' if code else 'pass')
    return info,frames


def save(info,frames,out):
    out.mkdir(parents=True,exist_ok=False)
    payload=json.dumps(info,ensure_ascii=False,allow_nan=False,indent=2)
    (out/'report.json').write_bytes((payload+'\n').encode())
    template=Path(__file__).with_suffix('.html').read_text('utf8')
    with (out/'index.html').open('w',encoding='utf8',newline='\n') as f:
        before,after=template.split('/*LAYERS*/')
        f.write(before.replace('/*DATA*/',payload.replace('<',r'\u003c')))
        f.write('[')
        for i,layer in enumerate(frames):
            if i:f.write(',')
            f.write(json.dumps(layer,allow_nan=False,separators=(',',':')))
        f.write(']'+after)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('--plate',type=int)
    parser.add_argument('--out',type=Path,required=True)
    a=parser.parse_args()
    try:
        info,frames=analyse(a.input.read_bytes(),a.plate)
        info['file']=a.input.name
        save(info,frames,a.out)
        code=info['code']
        result=dict(code=code,scope=info['scope'],decision=info['decision'],page=str(a.out/'index.html'),
                    sha256=info['sha256'],layers=len(info['layers']),segments=info.get('counts',{}).get('deposited',0),
                    issues=len(info['issues']),first=next(iter(info['issues']),None))
    except Exception as e:
        code=3
        result=dict(code=3,decision='error',reason=str(e)[:240])
    print(json.dumps(result))
    return code


if __name__=='__main__':
    sys.exit(main())

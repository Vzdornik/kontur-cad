"""Единая приёмка по закреплённому плану. Каждый прогон пересчитывает исходные файлы."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parent))
from engineering import read_json
import proof_json
import requirements as rq
import product
import toolpath
from stepdiff import Unverified,require
from acceptance_page import render

VERSION='1.13.0'
DECISIONS=('pass','finding','unverified','error')
CODES={'pass':0,'fail':1,'unverified':2,'error':3}
SCHEMA='kontur.accept/1'


def dump(data):
    return (json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(raw):
    obj=read_json(raw)
    require(isinstance(obj,dict),'Нужен объект JSON')
    return obj


def pin(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value)


def link(path,root):
    return dict(file=Path(os.path.relpath(path.resolve(),root.resolve())).as_posix(),sha256=sha(path.read_bytes()))


def valid_link(item):
    return isinstance(item,dict) and set(item)=={'file','sha256'} and rq.valid_string(item['file']) and pin(item['sha256'])


def validate(plan):
    fields={'schema','title','reference','cards'}
    require(fields<=set(plan)<=fields|{'delivery','paths'} and plan['schema']==SCHEMA and
            rq.valid_string(plan['title']) and valid_link(plan['reference']),'Проверьте схему плана приёмки')
    for key in ('cards','paths'):
        if key not in plan:
            continue
        rows=plan[key]
        require(isinstance(rows,list) and rows and all(map(valid_link,rows)) and
                len({x['sha256'] for x in rows})==len(rows),'Пустой список или повтор карты · '+key)
    if 'delivery' in plan:
        d=plan['delivery']
        require(isinstance(d,dict) and set(d)=={'map','files'} and valid_link(d['map']),'Нужна карта product и перечень файлов')
        files=d['files']
        require(isinstance(files,list) and files and all(rq.valid_string(s) and '\\' not in s and
                not Path(s).is_absolute() and '..' not in Path(s).parts and Path(s).as_posix()==s
                and Path(s).suffix.lower() in ('.step','.stp','.stl','.3mf') for s in files)
                and len(set(s.casefold() for s in files))==len(files),'Проверьте список комплекта')
        kinds=Counter(Path(s).suffix.lower() for s in files)
        require(kinds['.step']+kinds['.stp']==1 and kinds['.stl'] and kinds['.3mf'],'Нужны сборочный STEP, STL и 3MF')


def initialize(a):
    require(a.reference and a.card and not a.step and not a.previous and not a.out and not a.expect_plan,
            'Для --init укажите --reference, --card и --plan')
    root=a.plan.parent
    plan=dict(schema=SCHEMA,title=a.title or a.reference.stem,reference=link(a.reference,root),
              cards=[link(p,root) for p in a.card])
    for p,item in zip(a.card,plan['cards'],strict=True):
        raw=p.read_bytes()
        card=read(raw)
        rq.validate(card)
        require(sha(raw)==item['sha256'] and card['reference_sha256']==plan['reference']['sha256'],
                'Карта не соответствует эталону · '+p.name)
    if a.package or a.map:
        require(a.package and a.map,'Укажите вместе --package и --map')
        files=product.sources(a.package)
        plan['delivery']=dict(map=link(a.map,root),files=sorted(files))
        product.options(a.map.read_bytes())
        require(any(sha(p.read_bytes())==plan['reference']['sha256'] for p in files.values()
                    if p.suffix.lower() in ('.step','.stp')),'В исходном комплекте другой STEP')
    if a.path_card:
        plan['paths']=[link(p,root) for p in a.path_card]
        for p in a.path_card:
            require(pin(read(p.read_bytes()).get('sha256')),'В карте траекторий нужен SHA-256 G-кода')
    validate(plan)
    raw=dump(plan)
    with a.plan.open('xb') as stream:
        stream.write(raw)
    return 0,dict(scope='plan_created',plan_sha256=sha(raw),cards=len(plan['cards']),accepted=False)


def decide(rows):
    states={r['status'] for r in rows if r['level']=='required'}
    return next((CODES[k] for k in ('error','fail','unverified','pass') if k in states),2)


def progress(rows,level):
    c=Counter(r['status'] for r in rows if r['level']==level)
    return {k:c[k] for k in CODES}


def validate_motion(data,r,s):
    if 'move' not in s:
        require(s['status']=='unverified','Нет отчёта о движении')
        return
    move=data['moves'][s['move']]
    samples=move['samples']
    law=r['law']
    grouped=r['kind']=='group_travel'
    names={p['id']:p['source'] for p in data['parts']}
    participants=r['moving']+r['fixed'] if grouped else r['pair']
    ids=move['ids']
    require(s['ids']==ids and [names[k] for k in ids]==participants and move['budget']==r['budget'],
            'Не совпал состав участников')
    expected=law if grouped else dict(law,moving=ids[0])
    require(proof_json.same_document(expected,move['motion']),'Изменился закон движения')
    require(samples and len(samples)==s['samples']<=r['budget'] and samples[0]['q']==0 and
            samples[-1]['q']==law['end'] and len(move['unresolved'])==s['unresolved'],'Неполный ход')
    qs=[v['q'] for v in samples]
    require(all((b-a)*law['end']>0 for a,b in zip(qs,qs[1:])),'Неверный порядок отсчётов')
    if grouped:
        count=math.ceil(abs(law['end'])/law['step']-1e-10)
        require(qs==[i*math.copysign(law['step'],law['end']) for i in range(count)]+[law['end']],
                'Пропущено положение группы')
        pairs=[(a,b) for a in r['moving'] for b in r['fixed']]
        cov=s['coverage']
        require(cov==move['coverage'] and cov['total']==len(names) and cov['included']==len(ids)
                and cov['measurements']==len(pairs)*len(samples) and cov['cross_pairs']==len(pairs)
                and s['outside']==[names[i] for i in sorted(set(names)-set(ids))]
                and cov['all_included']==(not s['outside'])
                and not (s['status']=='pass' and r.get('require_all') and s['outside']),
                'Не подтверждён состав движения')
        require([(names[p['ids'][0]],names[p['ids'][1]]) for p in move['pairs']]==pairs,'Не совпали пары')
    else:
        pairs=[tuple(r['pair'])]
        s['coverage']=dict(included=2,total=len(names),measurements=len(samples),cross_pairs=1)
        if s['status']=='pass':
            require(all(abs(b-a)<=law['step']+1e-7 for a,b in zip(qs,qs[1:])),'Пропуск в сетке движения')
    rules={tuple(item['ids']):item for item in r.get('overrides',[])}
    first=None
    for i,v in enumerate(samples):
        hits=v['pairs'] if grouped else [v]
        require(len(hits)==len(pairs),'Неполное измерение пар')
        endpoint='start' if not i else 'end' if i==len(samples)-1 else None
        for pair,hit in zip(pairs,hits,strict=True):
            spec=rules.get(pair,r)
            gap,vol=hit['gap_mm'],hit['volume_mm3']
            require(rq.number(gap) and rq.number(vol) and gap>=0 and vol>=0,'Некорректное измерение')
            contact=endpoint in spec.get('contact_at',[])
            touch=gap<=rq.motion.EPS
            if contact:
                bad=vol>0 or not touch
            elif touch:
                bad=vol>0 or not spec.get('allow_touch',False)
            else:
                bad=vol>0 or spec['min_mm']-gap>rq.motion.phases.GAP_ROUNDOFF_MM
            require(hit['bad'] is bad,'Не совпал итог измерения пары')
            if bad and first is None:
                first=i
                s['conflict']=dict(pair=list(pair),kind=hit['kind'],gap_mm=gap,volume_mm3=vol)
        require(v['bad']==any(h['bad'] for h in hits),'Пропущено нарушение в положении')
    require(first==s['first_bad'] and (first is not None)==(s['status']=='fail')
            and s['first_q']==(None if first is None else samples[first]['q'])
            and (s['status']!='pass' or move['status']=='clear_samples' and not move['unresolved']),
            'Не подтверждён итог движения')


class Run:
    def __init__(self,a):
        self.a=a
        self.root=a.plan.parent
        self.inputs={}
        self.files={}
        self.rows=[]
        self.coverage=[]
        self.package=None
        self.probes={}
        self.jobs=[]
        self.binding='outside_plan'
        self.candidate=None
        self.previous=None
        self.plan_sha=None
        self.title=a.step.stem

    def track(self,path,role,expected=None):
        data=path.read_bytes()
        digest=sha(data)
        require(self.inputs.setdefault(path,digest)==digest,'Во время проверки изменился файл '+path.name)
        self.files[role]=dict(name=path.name,sha256=digest)
        require(expected is None or expected==digest,'Контрольная сумма не совпала · '+path.name)
        return data

    def pinned(self,item,role):
        p=self.root/item['file']
        return p,self.track(p,role,item['sha256'])

    def row(self,section,label,status,detail='',**extra):
        self.rows.append(dict(section=section,label=label,status=status,detail=detail,
                              level=extra.pop('level','required'),**extra))

    def guard(self,section,action):
        try:
            return action()
        except (Unverified,FileNotFoundError) as e:
            self.row(section,'Недостаточно данных','unverified',str(e)[:360])
        except Exception as e:
            self.row(section,'Проверка прервана','error',(type(e).__name__+' · '+str(e))[:360])

    def model(self,item,n,ref):
        folder='model-'+str(n)
        card_path,raw=self.pinned(item,folder)
        card=read(raw)
        rq.validate(card)
        require(card['reference_sha256']==self.plan['reference']['sha256'],'Карта другого эталона')
        require(self.candidate and ref,'Нет подтверждённого STEP или эталона')
        out=self.a.out/folder
        code,summary=rq.execute(SimpleNamespace(step=self.a.step,reference=ref,card=card_path,
                 expect_card=item['sha256'],previous=self.a.previous if self.previous else None,out=out))
        data=read((out/'report.json').read_bytes())
        audit=data['audit']
        checks=audit['checks']
        require(data['scope']=='requirements' and data['sha256']==summary['sha256']==self.candidate and
                audit['reference']['sha256']==card['reference_sha256'] and
                audit['previous']['sha256']==(self.previous or card['reference_sha256']) and
                audit['card_sha256']==summary['card_sha256']==item['sha256'] and audit['engine']==VERSION and
                data['code']==code==CODES[audit['gate']]==CODES[summary['gate']] and
                data['decision']==DECISIONS[code] and (out/'index.html').is_file() and
                proof_json.same_document(card['requirements'],[x['rule'] for x in checks]),
                'Не совпали входы, состав или итог проверок')
        rows=[]
        for c in checks:
            r,s=c['rule'],c['now']
            kind=r['kind']
            state=s['status']
            require(state in ('pass','fail','unverified'),'Неизвестный итог')
            if kind in ('travel','group_travel'):
                validate_motion(data,r,s)
            basis=('manual' if kind=='manual' else 'sampled' if kind in
                   ('plane_lock','travel','group_travel') else 'model')
            rows.append(dict(section=card['title'],source=folder,id=r['id'],label=r['label'],kind=kind,basis=basis,
                   level=r['level'],status=state,detail=s.get('reason',''),change=c['change'],
                   motion_unit='°' if kind in ('travel','group_travel') and r['law']['kind']=='rotation' else ' мм',
                   now=s,before=c['before']['status'],href=folder+'/index.html#'+r['id']))
        require(decide(rows)==code and all(progress(rows,l)[k]==audit[l][k]==summary[l][k]
                for k in ('pass','fail','unverified') for l in ('required','wish')),'Ошибка подсчёта результатов')
        self.rows.extend(rows)

    def delivery(self):
        a=self.a
        d=self.plan['delivery']
        require(a.package,'По плану нужен --package с комплектом изделия')
        paths=product.sources(a.package)
        self.package={k:sha(p.read_bytes()) for k,p in paths.items()}
        expected=set(d['files'])
        missing=sorted(expected-set(paths))
        extra=sorted(set(paths)-expected)
        section='Комплект изделия'
        self.row(section,'Состав STEP, STL и 3MF','fail' if missing or extra else 'pass',
                 ' · '.join(s for s in ['Нет файлов — '+', '.join(missing) if missing else '',
                  'Лишние — '+', '.join(extra) if extra else ''] if s) or str(len(expected))+' файлов',
                 missing=missing,extra=extra)
        steps=[k for k in paths if k.lower().endswith(('.step','.stp'))]
        require(len(steps)==1 and self.candidate,'Нужен один проверяемый STEP')
        same=self.package[steps[0]]==self.candidate
        self.row(section,'Редакция сборки','pass' if same else 'fail',
                 'STEP совпал с проверяемым файлом' if same else 'В комплект попала другая сборка')
        require(same,'Сопоставление сеток остановлено из-за другой редакции')
        require(any(k.lower().endswith('.stl') for k in paths) and any(k.lower().endswith('.3mf') for k in paths),
                'Для сверки сеток нужны STL и 3MF')
        _,raw=self.pinned(d['map'],'product')
        report,views,cards=product.analyse(a.package,raw)
        require(report['files']==self.package and report['map_sha256']==sha(raw),'Подмена комплекта')
        product.save(report,a.out/'product',views,cards)
        self.probes={p['name']:p for p in product.probe_cards(report,cards)}
        issues=report['issues']
        result='finding' if any(r['kind']=='finding' for r in issues) else 'unverified' if issues else 'pass'
        require(report['status']==result,'Противоречивый результат product')
        c=report['counts']
        require(result!='pass' or (c['matched_steps']==c['components'] and c['matched_stls']==c['stls']
                and not c['unassigned'] and report['material_complete']),'Неполная карта изделия')
        text=f"Связано позиций {c['matched_steps']} из {c['components']} · STL {c['matched_stls']} из {c['stls']} · столов {c['plates']}"
        self.row(section,'Геометрия STEP ↔ STL ↔ 3MF','fail' if result=='finding' else result,
                 text+(' · '+issues[0]['reason'] if issues else ''),issues=issues,counts=c,href='product/report.html')

    def paths(self,item,n):
        tag='paths-'+str(n)
        file,data=self.pinned(item,tag)
        spec=read(data)
        require(pin(spec.get('sha256')),'Не закреплён G-код')
        self.track(file.parent/spec['gcode'],tag+'-gcode',spec['sha256'])
        require(self.candidate==self.plan['reference']['sha256'],'G-код привязан только к исходному STEP')
        result=toolpath.analyse(spec,file.parent)
        expected=[(c['id'],n,z) for c in spec['checks'] for n,z in c['layers']]
        actual=[(c['id'],c['layer'],c['z_mm']) for c in result['checks']]
        require(result['gcode_sha256']==spec['sha256'] and result['checks_total']==len(expected) and actual==expected,
                'Состав проверок траекторий изменился')
        toolpath.save(result,self.a.out/tag)
        self.jobs.append((spec,result.get('selected')))
        state={'clear_samples':'pass','violation':'fail','unverified':'unverified'}[result['status']]
        if state=='pass':
            require(result['parse_complete'] and result['checks_complete']==result['checks_total'] and
                    not result['violations'],'Есть незавершённые проверки траекторий')
        self.row('Траектории',spec['name'],state,
                 f"Проверено областей {result['checks_complete']} из {result['checks_total']} · нарушений {result['violations']}",
                 href=tag+'/report.html',basis='sampled')

    def bind_jobs(self):
        """One current product card per geometric plate. No positive default for missing evidence."""
        seen=set()
        conflicts=[]
        missing=[]
        for spec,selected in self.jobs:
            name=spec['name']
            expected=self.probes.get(name)
            if not expected or name in seen:
                missing.append(name+' · нет однозначной карты текущего стола')
                continue
            seen.add(name)
            if spec['part_to_bed']!=expected['part_to_bed'] or spec['checks']!=expected['checks']:
                conflicts.append(name+' · различаются щупы, слои или преобразование')
            link=spec.get('product_link')
            if not isinstance(link,dict) or link.get('schema')!='kontur.probes/1':
                missing.append(name+' · заново создайте probes через product')
            elif not proof_json.same_document(link,expected['product_link']):
                conflicts.append(name+' · изменилась редакция, позиция или привязка карты')
            plate=expected['product_link']['job_plate']
            if selected and plate is None:
                missing.append(name+' · укажите номер нарезанного стола в job_plates')
            elif (selected['plate'] if selected else None)!=plate:
                conflicts.append(name+' · выбран другой стол нарезки')
        if not self.probes or seen!=self.probes.keys() or len(self.jobs)!=len(self.plan['paths']):
            missing.append('Не все столы с контрольными областями сопоставлены с программами')
        state='fail' if conflicts else 'unverified' if missing else 'pass'
        self.binding=state
        self.row('Связь файлов','Контрольные области комплекта и нарезки',state,
                 ' · '.join(conflicts+missing) or f'Сверено столов {len(seen)}. Проверены привязки и щупы плана.')

    def verify_inputs(self):
        for path,digest in self.inputs.items():
            require(sha(path.read_bytes())==digest,'Изменён входной файл · '+path.name)
        if self.package is not None:
            current={k:sha(p.read_bytes()) for k,p in product.sources(self.a.package).items()}
            require(current==self.package,'Комплект изменился во время проверки')

    def run(self):
        a=self.a
        raw=self.track(a.plan,'plan')
        self.plan_sha=sha(raw)
        require(not a.expect_plan or self.plan_sha==a.expect_plan,'Не совпала контрольная сумма плана')
        plan=self.plan=read(raw)
        validate(plan)
        self.title=plan['title']
        if a.expect_plan is None:
            self.row('Основание','План не закреплён','unverified','Предпросмотр. Проверьте план и передайте его SHA-256 через --expect-plan.')
        self.candidate=self.guard('Входные файлы',lambda:sha(self.track(a.step,'step')))
        ref=self.guard('Эталон',lambda:self.pinned(plan['reference'],'reference')[0])
        if a.previous:
            self.previous=self.guard('Предыдущая редакция',lambda:sha(self.track(a.previous,'previous')))
        self.coverage.append('Карт требований по плану — '+str(len(plan['cards'])))
        for n,item in enumerate(plan['cards'],1):
            self.guard('Карта '+str(n),lambda:self.model(item,n,ref))
        if 'delivery' in plan:
            self.guard('Комплект изделия',self.delivery)
        else:
            self.coverage.append('Комплект STL и 3MF вне плана')
            if a.package:
                self.row('Комплект изделия','Комплект передан без карты','unverified','В плане отсутствует delivery')
        if not plan.get('paths'):
            self.coverage.append('G-код вне плана')
        for n,item in enumerate(plan.get('paths',[]),1):
            self.guard('Траектории '+str(n),lambda:self.paths(item,n))
        if plan.get('paths') and 'delivery' in plan:
            self.binding='unverified'
            self.guard('Связь файлов',self.bind_jobs)
        elif plan.get('paths'):
            self.coverage.append('Соответствие комплекта и нарезки вне плана')
        self.guard('Целостность',self.verify_inputs)

    def finish(self):
        rows=self.rows
        code=decide(rows)
        for row in rows:
            row.setdefault('basis','files')
        self.coverage.append('Физические свойства и готовность к изготовлению не подтверждены')
        if any(r.get('kind') in ('travel','group_travel') for r in rows):
            self.coverage.append('Движение проверяется по отдельным положениям. Непрерывность хода не доказана')
        if self.binding!='outside_plan':
            self.coverage.append('Связь комплекта и нарезки · '+{
                'pass':'сверены заданные области','fail':'обнаружено расхождение',
                'unverified':'недостаточно данных'}[self.binding])
        limits=dict(binding=self.binding,continuous_proof=False,manufacturing_approved=False)
        report=dict(schema='kontur.acceptance/1',version=VERSION,title=self.title,scope='accept',**limits,
                    code=code,decision=DECISIONS[code],accepted=code==0,physical_verified=False,
                    plan_sha256=self.plan_sha,expected_plan=self.a.expect_plan,inputs=self.files,
                    package=self.package,coverage=self.coverage,checks=rows,
                    required=progress(rows,'required'),wish=progress(rows,'wish'))
        page=render(report)
        (self.a.out/'report.json').write_bytes(dump(report))
        (self.a.out/'index.html').write_bytes(page.encode())
        return code,dict(scope='accept',page=str(self.a.out/'index.html'),accepted=code==0,
                        physical_verified=False,**limits,
                        plan_sha256=self.plan_sha,sha256=self.candidate,required=report['required'],wish=report['wish'])


def execute(a):
    if a.init:
        return initialize(a)
    require(a.step and a.out and not any((a.reference,a.card,a.path_card,a.map,a.title)),
            'Укажите текущий STEP, --plan и новый --out. Создание плана выполняется отдельно.')
    require(a.expect_plan is None or pin(a.expect_plan),'Некорректный SHA-256 плана')
    require(not a.out.exists(),'Нужен новый выходной каталог')
    a.out.mkdir(parents=True,exist_ok=False)
    run=Run(a)
    run.guard('План приёмки',run.run)
    return run.finish()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('step',type=Path,nargs='?')
    p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--expect-plan')
    p.add_argument('--out',type=Path)
    p.add_argument('--previous',type=Path)
    p.add_argument('--package',type=Path)
    p.add_argument('--init',action='store_true')
    p.add_argument('--reference',type=Path)
    p.add_argument('--card',type=Path,action='append')
    p.add_argument('--map',type=Path)
    p.add_argument('--path-card',type=Path,action='append')
    p.add_argument('--title')
    try:
        code,result=execute(p.parse_args())
    except Exception as e:
        code=2 if isinstance(e,(Unverified,FileNotFoundError)) else 3
        result=dict(accepted=False,reason=str(e)[:320])
    print(json.dumps(dict(code=code,decision=DECISIONS[code],**result)))
    return code


if __name__=='__main__':
    sys.exit(main())

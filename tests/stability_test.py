"""Read-only review of the distributed kits. All generated inputs are offline fixtures."""
import sys, json, hashlib, math, zipfile, shutil
from pathlib import Path
from types import SimpleNamespace as NS
from importlib.metadata import version

import tempfile
v="1.13.0"
kit=Path(__file__).resolve().parents[1]/"kit"
temp=tempfile.TemporaryDirectory() if len(sys.argv)==1 else None
run=Path(temp.name) if temp else Path(sys.argv[1]).resolve()
if not temp: run.mkdir(parents=True,exist_ok=False)
def sha(f): return hashlib.sha256(f.read_bytes()).hexdigest()
def load(f): return json.loads(f.read_bytes())
def write(f,obj):
    f.write_bytes((json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode())
    return f
sys.path[:0]=[str(kit/'tools'),str(kit.parent/'tests')]
import cadquery as cq
import requirements as rq, toolpath as tp, product, product_test, stepdiff
gate=True
if gate: import accept
import slicer
cases={}
info=dict(release=v,python=sys.version.split()[0],
          deps={k:version(k) for k in ('cadquery','cadquery-ocp','numpy')},cases=cases)
def record(tag,**d):
    cases[tag]=d
    write(run/'measurements.json',info)
    print(tag,d.get('code'),d.get('statuses',d.get('path','')),flush=True)

def box(x,y,z,*p): return cq.Solid.makeBox(x,y,z,p or (0,0,0))
def asm(name,**parts):
    f=run/(name+'.step')
    s=cq.Assembly(name='fixture')
    for k,obj in parts.items(): s.add(obj,name=k)
    s.export(str(f))
    return f
def rule(kind,**extra):return dict(kind=kind,**extra)
def base(init=False,**kw):
    d=dict(reference=None,previous=None,package=None,card=None,title=None,map=None,step=None,
           path_card=None,expect_plan=None,out=None)
    d.update(kw)
    return NS(init=init,**d)
def plan(tag,ref,rules,path=None,folder=None,spec=None):
    rows=[dict(r,label=r.get('label',r['kind']),id='R'+str(i),level='required') for i,r in enumerate(rules)]
    c=write(run/(tag+'-requirements.json'),dict(schema='kontur.requirements/1',title=tag,
            reference_sha256=sha(ref),requirements=rows))
    if not gate:return (ref,c,sha(c))
    p=run/(tag+'-plan.json')
    code,result=accept.execute(base(True,reference=ref,card=[c],path_card=[path] if path else None,
                                 map=spec,package=folder,plan=p))
    assert code==0 and sha(p)==result['plan_sha256']
    return p,result['plan_sha256']
def judge(tag,p,candidate,folder=None,**meta):
    out=run/tag
    if gate:
        code,res=accept.execute(base(step=candidate,package=folder,out=out,plan=p[0],expect_plan=p[1]))
    else:
        code,res=rq.execute(base(step=candidate,reference=p[0],card=p[1],expect_card=p[2],out=out))
    report=load(out/'report.json')
    checks=(report if gate else report['audit'])['checks']
    now=[c['now'] for c in checks if 'now' in c]
    statuses=[c.get('status',c.get('now',{}).get('status')) for c in checks]
    fields=['value','intersection','contact','samples','first_bad','first_q','unresolved','delta','reason']
    values=[{k:n[k] for k in fields if k in n} for n in now]
    if tag.startswith('D04') and now:
        meta['projected_z']=[q[2] for q in now[0].get('observed',{}).get('points',[])]
    if tag.startswith(('D01','R02')):
        sub=next(out.glob('*/report.json')) if gate else out/'report.json'
        motion=load(sub)['moves'][0]
        meta.update(continuous_proof=motion.get('continuous_proof'),
                    poses=[[s['q'],s['gap_mm'],s['volume_mm3']] for s in motion['samples']])
    if folder:
        meta.update(product_x=load(out/'product/report.json')['windows'][0]['bed_xy'][0][0],
                    path_x=load(out/'paths-1/report.json')['checks'][0]['bed_xy'][0][0])
    record(tag,code=code,accepted=res.get('accepted'),statuses=statuses,values=values,**meta)
def group(end=1,step=.5):
    return rule('group_travel',moving=['plate'],fixed=['stop'],overrides=[],min_mm=.1,
          allow_touch=False,require_all=True,budget=10,
          law=dict(kind='translation',axis=[1,0,0],pivot=[0,0,0],start=0,end=end,step=step))

one=box(10,10,10)
many=cq.Compound.makeCompound([one,box(2,2,2,20,0,0)])
ref=asm('A',plate=many,stop=box(2,2,2,14,4,4))
collision=asm('B',plate=many,stop=box(2,2,2,4,4,4))
single=asm('single',plate=one,stop=box(2,2,2,4,4,4))
cavity=asm('cavity',plate=cq.Compound.makeCompound([one.cut(box(6,6,6,2,2,2)),box(2,2,2,20,0,0)]),
           stop=box(2,2,2,4,4,4))
pair=['plate','stop']
p=plan('D01',ref,[rule('no_overlap',pair=pair),rule('gap',pair=pair,min_mm=1),group()])
for tag,step in [('free',ref),('inside',collision),('single',single),('cavity',cavity)]:
    judge('D01-'+tag,p,step)
m=rq.Model(collision,collision.read_bytes())
a,b=[m.bodies[m.unique(k)] for k in pair]
volumes=[s.intersect(t).Volume() for s in a.Solids() for t in b.Solids()]
assert math.isclose(sum(volumes),2**3,abs_tol=1e-8)
cases['D01-inside'].update(solids=[len(s.Solids()) for s in (a,b)],common_per_solid=volumes,
                           reverse=rq.check(rule('no_overlap',pair=pair[::-1]),m,m)['status'])

f=asm('rails',plate=box(.1,2,2),stop=box(.1,2,2,.5,0,0))
for delta in [1,.5]:
    tag='R02-'+str(delta)
    judge(tag,plan(tag,f,[group(2,delta)]),f)

size=asm('dimension',plate=box(20,4,2))
limits=[dict(value=20,tol=.05),dict(lock=.05),dict(min=19.95,max=20.05)]
p=plan('D05',size,[rule('size',axis='X',part='plate',limit=l) for l in limits])
for x in [20.05,19.95,20.05001,20]:
    judge('D05-'+str(x),p,asm('size'+str(x),plate=box(x,4,2)))

block=asm('block',plate=box(10,4,2))
moved=asm('moved',plate=box(10,4,2,2,0,0))
p=plan('D06',block,[rule('inventory'),rule('form',part='plate')])
for name,tail in [('clean',b''),('concat',moved.read_bytes()),('junk',b'INVALID')]:
    f=run/(name+'.step')
    f.write_bytes(block.read_bytes()+tail)
    try: stepdiff.read_shape(f); pre='read'
    except Exception as e: pre=str(e)[:110]
    judge('D06-'+name,p,f,stepdiff=pre)

if (kit/'tools/features.py').exists():
    import features
    solid=box(1000,10,3).cut(cq.Solid.makeCylinder(1,5,(5,5,-1)))
    flat=asm('flat',plate=solid)
    model=rq.Model(flat,flat.read_bytes())
    top=next(r for r in features.suggest(model,'Tilt')['proposals']
             if r['rule']['kind']=='plane_lock' and r['nominal']['normal']==[0,0,1])
    points=top['nominal']['points']
    p=plan('D04',flat,[dict(top['rule'],tol=.0003)])
    for sign in [0,1,-1]:
        theta=sign*9e-7
        part=solid.rotate((0,0,3),(0,1,3),math.degrees(theta))
        f=asm('tilt'+str(sign),plate=part)
        analytic=[abs(q[0]*math.sin(theta)) for q in points]
        rev=features.inspect_plane(part,dict(tol=.0003),dict(top['nominal'],points=points[::-1]))
        judge('D04-'+str(sign),p,f,expected_max=max(analytic),outside=sum(x>.0003 for x in analytic),
              points=len(points),reversed_points=rev['status'],reverse_value=rev['value'])

head="""; generated by OrcaSlicer 2.5.2
; gcode_flavor = klipper
G21
G90
M82
G92 E0
;LAYER_CHANGE
;Z:0.2
;HEIGHT:0.2
;WIDTH:0.4
;TYPE:Outer wall
G1 X0 Y5 Z0.2
G1 X10 E0.5
"""
I=[[int(i==j) for j in range(4)] for i in range(4)]
def route(tag,code,layer=1):
    g=run/(tag+'.gcode')
    g.write_bytes(code.encode())
    x=2 if layer==2 else 12
    spec=dict(name=tag,gcode=g.name,sha256=sha(g),part_to_bed=I,checks=[dict(
        kind='empty',family='any',id='slot',layers=[[layer,layer*.2]],points=[[x,4,0],[x+6,4,0],[x,6,0]])])
    c=write(run/(tag+'.json'),spec)
    r=tp.analyse(spec,run)
    data=dict(path=r['status'],segments=len(r['segments']),feed=sum(s['feed_e'] for s in r['segments']),
              z=r['layers'][-1].get('actual_z_mm') if r['layers'] else None,complete=r['parse_complete'],
              reasons=[a['reason'] for a in r['issues']][:2])
    if gate:
        s,frames=slicer.analyse(g.read_bytes())
        data.update(slicer=s['code'],drawing_segments=sum(map(len,frames))//8)
        if tag=='D02-m82':
            slicer.save(dict(s,file=g.name),frames,run/'picture')
    if gate:
        judge(tag,plan(tag,block,[rule('inventory')],c),block,**data)
    else:record(tag,**data)
route('D02-m82',head+'G91\nG1 X10 E0.4\n')
route('D02-m83',head+'M83\nG91\nG1 X10 E0.4\n')
route('D02-absolute',head+'G1 X20 E0.9\n')
empty=head.replace('; gcode_flavor = klipper\n','').replace('2.5.2','2.5.0-rc')+';LAYER_CHANGE\n;Z:0.4\n'
route('D03-empty',empty,2)
route('D03-declared','; total layer number: 2\n'+empty,2)
route('D03-new',empty.replace('2.5.0-rc','2.5.2'),2)
route('D03-valid',empty+'G0 Z0.4\nG1 X20 E0.9\n',2)
for op in ['G2','G3']:
    for mode,suffix in [('G91','X10 Y0'),('G90','X20 Y5')]:
        route('D07-'+op+'-'+mode,head+f'M83\n{mode}\n{op} {suffix} I5 J0 E0.7\n')
route('D07-original',head+'G91\nG3 X10 Y0 I5 J0 E1.2\n')

from io import BytesIO
def package():
    folder=run/'initial'
    folder.mkdir()
    tile=box(10,4,2)
    tile.exportStl(str(folder/'tile.stl'))
    shutil.copyfile(asm('base',tile=tile.translate((7,0,0))),folder/'assembly.step')
    # Reuse the published synthetic triangle writer, then set the two independent placements.
    product_test.package(folder)
    template=(folder/'plate.3mf').read_bytes()
    shifted=run/'shifted'
    shutil.copytree(folder,shifted)
    for dest,x in [(folder,50),(shifted,80)]:
        with zipfile.ZipFile(BytesIO(template)) as src,zipfile.ZipFile(dest/'plate.3mf','w') as new:
            for n in src.namelist():
                body=src.read(n).replace(product_test.ROT.encode(),f'0 1 0 -1 0 0 0 0 1 {x} 30 0'.encode())
                new.writestr(zipfile.ZipInfo(n),body)
    ident='plate.3mf#1/1/1'
    return folder,shifted,dict(source='review',stl_unit='mm',expected=[ident],
        bindings=[dict(id=ident,name='tile',material='PLA',step_to_mesh=[ [1,0,0,-7],*I[1:] ])],
        windows=[dict(id='track',target=ident,feature='test',frame='step',kind='cover',family='wall',
                      points=[[8,2,0],[16,2,0]],layers=[[1,.2,.1]])])
folder,shifted,spec=package()
spec_file=write(run/'product.json',spec)
for name,value in [('valid',1),('bool',True),('text','1'),('null',None)]:
    test=load(spec_file)
    test['bindings'][0]['step_to_mesh'][0][0]=value
    path=write(run/('matrix-'+name+'.json'),test)
    try:
        data=product.analyse(folder,path.read_bytes())[0]
        record('D08-'+name,product=data['status'],xy=data['windows'][0]['bed_xy'])
    except Exception as e:
        record('D08-'+name,product='rejected',error=str(e)[:150])
if gate:
    ref=folder/'assembly.step'
    reports=[]
    cards=[]
    for tag,d,x in [('A',folder,48),('B',shifted,78)]:
        r,views,checks=product.analyse(d,spec_file.read_bytes())
        assert r['status']=='pass' and r['windows'][0]['bed_xy']==[[x,33],[x,41]],r['issues']
        reports.append(r)
        target=run/('product-'+tag)
        product.save(r,target,views,checks)
        g=run/('trace-'+tag+'.gcode')
        g.write_bytes((head.partition('G1 X0 Y5')[0]+f'G1 X{x} Y32 Z0.2\nG1 Y42 E0.5\n').encode())
        cards.append(write(run/('path-'+tag+'.json'),dict(load(target/'probes-1.json'),gcode=g.name,sha256=sha(g))))
    test=dict(load(cards[1]),gcode=load(cards[0])['gcode'],sha256=load(cards[0])['sha256'])
    conflict=tp.analyse(test,run)
    assert conflict['status']=='violation'
    write(run/'stale-path.json',test)
    rules=[rule('form',part='tile')]
    pinned=write(run/'pinned.json',dict(spec,files=reports[0]['files']))
    for name,mapfile in [('loose',spec_file),('pinned',pinned)]:
        p=plan('R01-'+name,ref,rules,cards[0],folder,mapfile)
        for tag,d in [('A',folder),('B',shifted)]:
            judge('R01-'+name+'-'+tag,p,ref,d,updated_probes_old_job=conflict['status'],
                  missed_mm=conflict['checks'][0]['missing_length_mm'])
    new=write(run/'updated.json',dict(spec,files=reports[1]['files']))
    for name,path in [('current',cards[1]),('stale',cards[0])]:
        p=plan('R01-renewed-'+name,ref,rules,path,shifted,new)
        judge('R01-renewed-'+name,p,ref,shifted)
info['inputs']={p.relative_to(run).as_posix():sha(p) for p in sorted(run.glob('*')) if p.is_file() and p.name!='measurements.json'}
write(run/'measurements.json',info)

import subprocess
subprocess.run([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).with_name("verdict_test.py")),str(run/"measurements.json")],check=True)

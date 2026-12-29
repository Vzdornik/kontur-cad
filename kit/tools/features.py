"""Reference features in world millimetres. No persistent face numbers or mesh sampling."""
import hashlib
import json
import math
from collections import Counter
import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Pnt, gp_Pnt2d
from OCP.TopAbs import TopAbs_IN
from stepdiff import require

FIELDS = {'bore_lock': {'part','feature','tol'}, 'plane_lock': {'part','feature','tol'},
          'datum_lock': {'part','base','tol'}}
EPS=1e-7


def validate(rule):
    tol=rule['tol']
    require(type(tol) in (int,float) and math.isfinite(tol) and tol>=0,'Нужен неотрицательный допуск в мм')
    if rule['kind']=='datum_lock':
        b=rule['base']
        require(b is None or isinstance(b,str) and b.strip() and len(b)<=500 and b!=rule['part'],
                'Выберите другую базовую деталь')
    else:
        f=rule['feature']
        require(isinstance(f,str) and len(f)==20 and all(c in '0123456789abcdef' for c in f),'Неверный код признака')


def coords(seq):
    return [round(x,8) or 0. for x in seq]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()[:20]


def middle(a,b):
    return [(x+y)/2 for x,y in zip(a,b)]


def center(model,key):
    box=model.boxes[key]
    return middle(box[:3],box[3:])


def cylinders(body):
    """Unify end-to-end lands left split by a cut, never across different solids."""
    for solid in body.Solids():
        lands=list(cylinder_faces(solid))
        for i,left in enumerate(lands):
            if left is None:
                continue
            while True:
                match=None
                for j in range(i+1,len(lands)):
                    right=lands[j]
                    if not right or abs(left['diameter']-right['diameter'])>EPS:
                        continue
                    a,b=left['a'],left['b']
                    c,d=right['a'],right['b']
                    if math.dist(a,c)<=EPS or math.dist(a,d)<=EPS:
                        a,b=b,a
                    if math.dist(b,d)<=EPS:
                        c,d=d,c
                    if math.dist(b,c)>EPS:
                        continue
                    v=(cq.Vector(b)-cq.Vector(a)).normalized()
                    w=(cq.Vector(d)-cq.Vector(c)).normalized()
                    if (v-w).Length>EPS:
                        continue
                    match=j
                    a,d=sorted((a,d))
                    left=dict(a=a,b=d,diameter=left['diameter'],length=round(math.dist(a,d),8))
                    lands[j]=None
                    break
                if match is None:
                    break
            yield left


def cylinder_faces(body):
    """Only complete internal cylindrical lands. A counterbore has multiple lands."""
    for face in body.Faces():
        if face.geomType()!='CYLINDER':
            continue
        u,v,start,end=BRepTools.UVBounds_s(face.wrapped)
        if abs(v-u-math.tau)>EPS or end-start<=EPS or face.innerWires():
            continue
        surf=BRepAdaptor_Surface(face.wrapped)
        cyl=surf.Cylinder()
        r=cyl.Radius()
        if r<=EPS or not math.isclose(face.Area(),math.tau*r*(end-start),rel_tol=1e-8,abs_tol=1e-9):
            continue
        axis=cyl.Axis().Direction().Coord()
        origin=cyl.Location().Coord()
        a,b=[coords(x+y*h for x,y in zip(origin,axis)) for h in (start,end)]
        point=surf.Value((u+v)/2,(start+end)/2).Coord()
        normal=face.normalAt(point).toTuple()
        if sum((x-y)*d for x,y,d in zip(point,middle(a,b),normal))>=0:
            continue
        a,b=sorted([a,b])
        yield dict(a=a,b=b,diameter=round(2*r,8),length=round(end-start,8))


def patches(body):
    """Select interior probes on up to six large planes. Ignore narrow slivers."""
    faces=sorted((f for f in body.Faces() if f.geomType()=='PLANE'),
                 key=lambda f:(-f.Area(),f.Center().toTuple()))
    total=0
    for face in faces:
        if total>=6 or face.Area()<1:
            break
        surf=BRepAdaptor_Surface(face.wrapped)
        u,v,s,t=BRepTools.UVBounds_s(face.wrapped)
        points=[]
        for i in (.2,.5,.8):
            for j in (.2,.5,.8):
                pt=gp_Pnt2d(u+i*(v-u),s+j*(t-s))
                if BRepClass_FaceClassifier(face.wrapped,pt,EPS).State()==TopAbs_IN:
                    points.append(coords(surf.Value(pt.X(),pt.Y()).Coord()))
        if len(points)<3:
            continue
        a,b,*others=map(cq.Vector,points)
        if not any((b-a).cross(c-a).Length>EPS for c in others):
            continue
        total+=1
        yield dict(normal=coords(face.normalAt().toTuple()),points=points)


def features(model,key,kind):
    if not hasattr(model,'feature_cache'):
        model.feature_cache={}
    tag=(key,kind)
    if tag not in model.feature_cache:
        func=cylinders if kind=='bore_lock' else patches
        model.feature_cache[tag]=list(func(model.bodies[key]))
    return model.feature_cache[tag]


def bore_error(old,new):
    a,b=old['a'],old['b']
    c,d=new['a'],new['b']
    ends=min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))
    return dict(ends=ends,diameter=abs(old['diameter']-new['diameter']),length=abs(old['length']-new['length']))


def inspect_bore(model,ref,key,origin,r,old):
    rows=[]
    for new in features(model,key,'bore_lock'):
        delta=bore_error(old,new)
        rows.append((max(delta.values()),delta,new))
    if not rows:
        return dict(status='fail',reason='Полный внутренний цилиндр не найден',value=None)
    rows.sort(key=lambda x:x[0])
    error,delta,new=rows[0]
    if error<=r['tol']+EPS:
        require(len(rows)==1 or rows[1][0]>r['tol']+EPS,'В допуск попали несколько участков')
        # A nearby surviving hole must never satisfy two different reference locations.
        nearby=sum(max(bore_error(other,new).values())<=r['tol']+EPS
                   for other in features(ref,origin,'bore_lock'))
        require(nearby==1,'Нельзя однозначно связать участок с эталоном')
    return dict(status='pass' if error<=r['tol']+EPS else 'fail',value=error,observed=new,
                deviation=delta,reason='' if error<=r['tol']+EPS else 'Ближайший участок вне допуска')


def inspect_plane(body,r,old):
    rows=[]
    for f in body.Faces():
        if f.geomType()!='PLANE':
            continue
        normal=f.normalAt().toTuple()
        if math.dist(normal,old['normal'])>1e-6:
            continue
        p=f.Center().toTuple()
        offsets=[math.fsum((i-j)*n for i,j,n in zip(p,q,normal)) for q in old['points']]
        shifted=[[x+offset*n for x,n in zip(q,normal)] for q,offset in zip(old['points'],offsets)]
        if all(BRepClass_FaceClassifier(f.wrapped,gp_Pnt(*q),EPS).State()==TopAbs_IN for q in shifted):
            worst=max(range(len(offsets)),key=lambda i:abs(offsets[i]))
            rows.append((abs(offsets[worst]),shifted,normal,worst,offsets))
    if not rows:
        return dict(status='fail',reason='Не сохранилась плоская опора во всех контрольных точках',value=None)
    rows.sort(key=lambda x:x[0])
    dist,points,normal,worst,offsets=rows[0]
    require(len(rows)==1 or rows[1][0]>r['tol']+EPS,'Подходят несколько плоских опор')
    return dict(status='pass' if dist<=r['tol']+EPS else 'fail',value=dist,tol=r['tol'],
                observed=dict(normal=list(normal),points=points,signed_offsets_mm=offsets,worst_index=worst))


def check(rule,model,ref,result):
    key=model.unique(rule['part'])
    result['ids']=[key]
    origin=ref.unique(rule['part'])
    kind=rule['kind']
    result['tol']=rule['tol']
    if kind=='datum_lock':
        base=rule['base']
        if base:
            result['ids'].append(model.unique(base))
        def measure(m,k):
            point=center(m,k)
            anchor=center(m,m.unique(base)) if base else [0,0,0]
            return dict(point=point,anchor=anchor,vector=[p-b for p,b in zip(point,anchor)])
        before=measure(ref,origin)
        after=measure(model,key)
        shift=math.dist(before['vector'],after['vector'])
        return dict(result,target=before,observed=after,value=shift,status='pass' if shift<=rule['tol']+EPS else 'fail')
    selected=[v for v in features(ref,origin,kind) if fingerprint(v)==rule['feature']]
    require(len(selected)==1,'В эталоне нет однозначного признака этой карты')
    result['target']=old=selected[0]
    hit=inspect_bore(model,ref,key,origin,rule,old) if kind=='bore_lock' else inspect_plane(model.bodies[key],rule,old)
    return dict(result,**hit)


def suggest(model,title):
    rows=[]
    skipped=[]
    def add(kind,label,keys,nominal,**kw):
        ident='R'+fingerprint([kind,kw])[:14]
        rows.append(dict(rule=dict(kind=kind,id=ident,label=label[:500],**kw),ids=keys,nominal=nominal))
    add('inventory','Состав и количество позиций',[],dict(count=len(model.names)))
    for k,name in model.names.items():
        if not isinstance(name,str) or not name.strip() or model.counts[name]!=1 or len(name)>500:
            skipped.append(dict(id=k,name=name,reason='Нужно уникальное имя длиной до 500 знаков'))
            continue
        for kind in ('bore_lock','plane_lock'):
            data=features(model,k,kind)
            counts=Counter(map(fingerprint,data))
            for i,f in enumerate(data,1):
                code=fingerprint(f)
                if counts[code]!=1:
                    skipped.append(dict(id=k,name=name,reason='Неоднозначный признак '+code))
                    continue
                tag=(f"Отверстие Ø{f['diameter']:g} × {f['length']:g}" if kind=='bore_lock'
                     else 'Плоскость · '+str(len(f['points']))+' точек')
                add(kind,f'{name} · {tag} · {i}',[k],f,part=name,feature=code)
        add('datum_lock',name+' · Положение центра',[k],dict(point=center(model,k)),part=name,base=None)
        add('form',name+' · Вся форма и положение',[k],None,part=name)
    require(len(set(r['rule']['id'] for r in rows))==len(rows),'Повтор кода предложения')
    return dict(schema='kontur.capture/1',reference_sha256=model.sha,title=title,skipped=skipped,proposals=rows)

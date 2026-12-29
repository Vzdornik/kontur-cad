"""Interleaved knuckles, axial clearances and integral stops along a straight rear edge."""
import math
import cadquery as cq
from stepdiff import require
import motion

box=cq.Solid.makeBox


def one(shape,label):
    shape=shape.clean()
    require(len(shape.Solids())==1 and shape.isValid() and shape.Volume()>0,
            'Проверьте присоединение проушин и упоров к детали '+label)
    return shape.Solids()[0]


def embed(base,cover,*,width,depth,height,lid,pin,centres,radial=.2,axial=.4,opening=115):
    """Rear edge parallel to X at (y=depth,z=height), outer left side x=0."""
    d,length=pin['d'],pin['length']
    require(isinstance(centres,list) and 1<=len(centres)<=6 and
            all(motion.number(v) for v in [width,depth,height,lid,d,length,radial,axial,opening,*centres])
            and (d,length) in ((8,16),(10,18)) and .1<=radial<=.5 and .2<=axial<=.8
            and 110<=opening<=120 and 4<=lid<=5 and height>=20 and depth>=20,
            'Проверьте ось, толщину крышки, зазоры и угол упора')
    require(min(centres)>=length/2+2 and max(centres)<=width-length/2-2
            and all(b-a>=length+2 for a,b in zip(centres,centres[1:])),
            'Нужны упорядоченные оси с запасом у края и между петлями')
    span=length-.4
    centre=6.6
    radius=d/2+2.4
    axis=depth+radius+1.6
    bore=d+2*radial
    pins=[]
    # Keep the 5 mm reference cover flush. Its projected seat is 0.9984 mm.
    beta=math.radians(opening-90)
    s,c=math.sin(beta),math.cos(beta)
    first=axis+radius+.45
    peak=max(lid,((first-axis+.95)*c-lid)/s)
    corner=axis+(lid+peak*s)/c
    last=max(first+1.8,corner+.5)
    floor=height-radius-.9
    profile=[(depth-1,height-15),(last,height-10),(last,height+peak),(corner,height+peak),
             (first,height+((first-axis)*c-lid)/s),(first,floor),(depth-1,floor)]
    for x in centres:
        def tube(dia,a,b):
            return cq.Solid.makeCylinder(dia/2,b-a,(a,axis,height),(1,0,0))
        left,right=x-span/2,x+span/2
        for a,b in [(left,x-centre/2-axial),(x+centre/2+axial,right)]:
            lug=tube(2*radius,a,b).fuse(box(b-a,axis-depth+1,6,(a,depth-1,height-6)))
            base=one(base.fuse(lug),'основание')
        leaf=tube(2*radius,x-centre/2,x+centre/2).fuse(
            box(centre,axis-depth+2,lid,(x-centre/2,depth-2,height)))
        cover=one(cover.fuse(leaf),'крышка')
        cutter=tube(bore,left-1,right+1)
        heel=cq.Workplane('YZ',origin=(left,0,0)).polyline(profile).close().extrude(span).val()
        base=one(base.cut(cutter).fuse(heel),'упор')
        cover=one(cover.cut(cutter),'проушина')
        pins.append(tube(d,x-length/2,x+length/2))
    dimensions=dict(pivot=[0,axis,height],centres_x=centres,bore=bore,barrel=2*radius,
                    pin_length=length,middle=centre,cheek=(span-centre)/2-axial,
                    axial=axial,radial=radial)
    return base,cover,pins,dimensions


def travel(moving,fixed,pins,dimensions,opening,step,extra=()):
    contacts=[dict(ids=[moving[0],fixed[0]],min_mm=0,allow_touch=False,contact_at=['start','end'])]
    contacts.extend(dict(ids=[moving[0],p],min_mm=round(dimensions['radial']-.001,6),allow_touch=False)
                    for p in pins)
    return dict(moving=moving,fixed=fixed,min_mm=0,allow_touch=False,overrides=contacts+list(extra),
                law=dict(kind='rotation',axis=[-1,0,0],pivot=dimensions['pivot'],start=0,end=opening,step=step),
                budget=512)


def generate(n,x,y,h,wall,lid,count,inset,radial,axial,opening,step_deg):
    require(type(count) is int and 1<=count<=6 and 2<=wall<=6 and 2*wall+10<min(x,y)
            and 20<=h<=300 and .5<=step_deg<=10,'Проверьте число петель, корпус и шаг')
    require(count>1 or inset==x/2,'Для одной петли задайте inset=x/2')
    centres=[inset] if count==1 else [inset+i*(x-2*inset)/(count-1) for i in range(count)]
    base=box(x,y,h).cut(box(x-2*wall,y-2*wall,h,(wall,wall,wall)))
    cap=box(x,y,lid,(0,0,h))
    body,cover,pins,dims=embed(base,cap,width=x,depth=y,height=h,lid=lid,pin=n.dim('pin'),
                               centres=centres,radial=radial,axial=axial,opening=opening)
    n.add('body',body,'Корпус с упорами','#207F7A',(0,0,0))
    n.add('cover',cover,'Откидная крышка','#E6E1D2',(0,0,h+20))
    names=[]
    for i,pin in enumerate(pins,1):
        key='pin'+str(i)
        names.append(key)
        n.add(key,pin,'Ось '+str(i),'#D89937',(0,22,10),'pin')
        n.gap('body',key,radial)
        n.gap('cover',key,radial)
    n.metrics.update(dims)
    n.rule('group_travel','Открытие до упоров',**travel(['cover'],['body',*names],names,dims,opening,step_deg))

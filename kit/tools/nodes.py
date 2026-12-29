"""Neutral parametric nodes. Millimetres, right-handed XYZ, rotation in degrees."""
import cadquery as cq
import insert_joint as joint
from stepdiff import require

box = cq.Solid.makeBox
TEAL, IVORY, GOLD, INK, STEEL = '#258881', '#e1e6e1', '#e9a43e', '#354c60', '#97b5c3'


def cylinder(d, h, x=0, y=0, z=0):
    return cq.Solid.makeCylinder(d/2, h, (x, y, z))


def hinge(n, length, thickness, radial, axial, start_deg, end_deg):
    pin = n.dim('pin')
    d, t = pin['d'], thickness
    require(45 <= length <= 250 and 2 <= t and t+axial <= pin['length']/2
            and .05 <= radial <= 1 and .05 <= axial <= 2, 'Проверьте длину оси и зазоры')
    require(0 < start_deg < end_deg <= 180 and end_deg-start_deg >= 1, 'Нужен ход от 1° в пределах 0…180°')
    leaf = box(length,18,t,(-10,-9,0)).cut(cylinder(d+2*radial,t))
    n.add('fixed',leaf.translate((0,0,-t)),'Нижняя пластина',INK,(0,0,-10))
    n.add('stop',box(6,8,8,(26,-4,0)),'Упор',GOLD,(12,0,3))
    n.add('arm',leaf.rotate((0,0,0),(0,0,1),start_deg).translate((0,0,axial)),
          'Поворотная пластина',TEAL,(0,0,12))
    n.add('pin',cylinder(d,pin['length'],z=-pin['length']/2),'Ось',STEEL,(0,0,32),'pin')
    n.gap('arm','pin',radial)
    n.gap('fixed','pin',radial)
    n.gap('arm','fixed',axial)
    n.travel('arm','stop','От %g° до %g° · шкала от начальной позы' % (start_deg,end_deg),
             [0,0,1],end_deg-start_deg,rotation=True)
    n.metrics.update(bore=d+2*radial, radial=radial, axial=axial)


def lid(n, x, y, h, wall, lid, plug, side_gap):
    b = wall+side_gap
    require(min(x,y)>2*b+2 and h>wall+plug and min(wall,lid,plug)>=1
            and .05<=side_gap<=2, 'Выступ, зазор или стенки не помещаются')
    base = box(x,y,h).cut(box(x-2*wall,y-2*wall,h,(wall,wall,wall)))
    cap = box(x,y,lid,(0,0,h)).fuse(box(x-2*b,y-2*b,plug,(b,b,h-plug)))
    n.add('body',base,'Корпус',TEAL,(0,0,0))
    n.add('cap',cap,'Крышка',IVORY,(0,0,h))
    n.metrics.update(side_gap=side_gap, bottom_gap=h-wall-plug, plug_x=x-2*b, plug_y=y-2*b)


def fastened(n, x,y,h,wall,lid,plug,inset,boss,depth,side_gap,relief,through):
    i,s = n.dim('insert'),n.dim('screw')
    require((i['d'],i['length'],i['pilot'],s['d'],s['length'],s['head'],s['height'],s['key']) ==
            (joint.OD,joint.LENGTH,joint.BORE,joint.SHANK,joint.UNDER_HEAD,joint.HEAD,joint.HEAD_HEIGHT,2.5)
            and depth>=i['depth_min'] and wall>=i['wall_min'], 'Несовместимый комплект M3')
    card = dict(insert=joint.INSERT,screw=joint.SCREW,size_mm=[x,y,h],wall_mm=wall,lid_mm=lid,
                plug_mm=plug,inset_mm=[inset,inset],boss_mm=boss,depth_mm=depth,compensation_mm=0,
                side_gap_mm=side_gap,relief_gap_mm=relief,through_mm=through,installer_mm=12,driver_mm=14)
    points = joint.validate(card)
    body,cap = joint.housing(card,points)
    base,top,*hardware = joint.fitted(card,body,cap,points)
    n.add('body',base,'Корпус после установки',TEAL,(0,0,0))
    for j in range(4):
        n.add('insert'+str(j+1),hardware[j],'Вставка '+str(j+1),GOLD,(0,0,21),'insert')
    n.add('cap',top,'Крышка',IVORY,(0,0,46))
    for j in range(4):
        n.add('screw'+str(j+1),hardware[j+4],'Винт '+str(j+1),INK,(0,0,73),'screw')
    n.extra = card
    n.metrics.update(stations=points,engagement=s['length']-lid,shank_gap=(through-s['d'])/2,
                     pilot_before=i['pilot'],side_gap=side_gap)


def latch(n, x,y,h,pitch,radial,recess,gap):
    m = n.dim('magnet')
    d,t,tol = m['d'],m['height'],m['tolerance']
    cut = d+2*radial
    require(min(x-pitch,y)>=cut+4 and pitch>=cut+2 and h>=t+recess+1 and
            tol/2<radial<=1 and tol<=recess<=2 and .05<=gap<=5, 'Недостаточный запас под магниты или неверный зазор')
    lower = box(x,y,h,(-x/2,-y/2,-h))
    upper = box(x,y,h,(-x/2,-y/2,gap))
    for j,u in enumerate((-pitch/2,pitch/2)):
        lower = lower.cut(cylinder(cut,t+recess,u,0,-t-recess))
        upper = upper.cut(cylinder(cut,t+recess,u,0,gap))
        a,b = 'bottom'+str(j+1),'top'+str(j+1)
        n.add(a,cylinder(d,t,u,0,-t-recess),'Нижний '+str(j+1),GOLD,(0,0,0),'magnet')
        n.add(b,cylinder(d,t,u,0,gap+recess),'Верхний '+str(j+1),STEEL,(0,0,9),'magnet')
        n.gap(a,b,gap+2*recess)
    n.add('base',lower,'Основание',INK,(0,0,-12))
    n.add('cover',upper,'Ответная планка',TEAL,(0,0,21))
    n.gap('base','cover',gap)
    n.metrics.update(pocket_d=cut,pocket_depth=t+recess,face_gap=gap+2*recess,
                     worst_magnet_gap=gap+2*(recess-tol))


def seat(n, wall,base,radial,shaft_gap,overhang):
    b = n.dim('bearing')
    d,w,hole = b['d'],b['width'],b['bore']
    require(2<=wall<=30 and 1<=base<=20 and .01<=min(radial,shaft_gap)
            and max(radial,shaft_gap)<=.5 and 1<=overhang<=50,'Проверьте размеры опоры и зазоры')
    pocket = d+2*radial
    outer = pocket+2*wall
    through = d-3
    body = cylinder(outer,base+w,z=-base).cut(cylinder(through,base+w,z=-base)).cut(cylinder(pocket,w))
    ring = cylinder(d,w).cut(cylinder(hole,w))
    shaft = cylinder(hole-2*shaft_gap,base+w+2*overhang,z=-base-overhang)
    n.add('housing',body,'Гнездо с буртиком',TEAL,(0,0,-9))
    n.add('bearing',ring,'Подшипник',STEEL,(0,0,7),'bearing')
    n.add('shaft',shaft,'Вал',GOLD,(0,0,31))
    n.gap('shaft','bearing',shaft_gap)
    n.metrics.update(pocket_d=pocket,shoulder_bore=through,shaft_d=hole-2*shaft_gap,radial=radial)


def slide(n, depth,side,cheek,pilot,side_depth,cheek_depth,travel):
    g = n.dim('guide')
    w,h,l = g['width'],g['height'],g['length']
    require(depth>=g['depth_min'] and 1<=travel<=l and min(side-side_depth,cheek-cheek_depth)>=3
            and 1<=pilot<=4 and min(side_depth,cheek_depth)>=2,'Проверьте глубину корпуса, присадку или ход')
    # +X into the cabinet. Blind holes face the guide from opposite sides.
    outer = box(depth,side,240,(0,-side,0))
    inner = box(l,cheek,140,(0,w,50))
    a = box(l,4.5,h,(0,0,120-h/2))
    b = box(l,4.5,h,(0,w-4.5,120-h/2))
    def drill(s,x,y,d,t):
        return s.cut(cq.Solid.makeCylinder(d/2,t,(x,y,120),(0,1,0)))
    for u in g['side']:
        outer = drill(outer,u,-side_depth,pilot,side_depth)
        a = drill(a,u,0,4.5,4.5)
    for u in g['drawer']:
        inner = drill(inner,u,w,pilot,cheek_depth)
        b = drill(b,u,w-4.5,4.5,4.5)
    n.add('side',outer,'Боковина корпуса',IVORY,(0,-128,0))
    n.add('outer',a,'Наружная секция',INK,(0,-52,0),'guide')
    n.add('middle',box(l,w-9,h,(0,4.5,120-h/2)),'Средняя секция',STEEL,(0,0,0),'guide')
    n.add('inner',b,'Внутренняя секция',GOLD,(0,52,0),'guide')
    n.add('cheek',inner,'Боковина ящика',TEAL,(0,128,0))
    n.gap('side','cheek',w)
    n.travel('cheek','side','Ход боковины относительно корпуса',[-1,0,0],travel)
    n.metrics.update(side_x=g['side'],cheek_x=g['drawer'],z=120,width=w,pilot=pilot)


def pull(n, x,y,thickness,offset):
    k = n.dim('handle')
    w,h,l,p = k['width'],k['depth'],k['length'],k['pitch']
    require(k['panel_min']<=thickness<=k['panel_max'] and x>=l+10 and y>=2*abs(offset)+w+10,
            'Ручка выходит за фасад или толщина вне диапазона')
    panel = box(x,y,thickness,(-x/2,-y/2,-thickness))
    bar = cq.Solid.makeCylinder(w/2,l,(-l/2,offset,h-w/2),(1,0,0))
    for u in (-p/2,p/2):
        panel = panel.cut(cylinder(k['hole'],thickness,u,offset,-thickness))
        bar = bar.fuse(cylinder(w-.5,h-w/2,u,offset,0))
    n.add('panel',panel,'Фасад',TEAL,(0,0,0))
    n.add('handle',bar,'Ручка',INK,(0,0,35),'handle')
    n.metrics.update(drill_x=[(x-p)/2,(x+p)/2],drill_y=y/2+offset,through=k['hole'])


from embedded import generate as embedded_hinge

GENERATORS = dict(embedded_hinge=embedded_hinge,hinge=hinge,lid=lid,joint=fastened,latch=latch,seat=seat,slide=slide,pull=pull)

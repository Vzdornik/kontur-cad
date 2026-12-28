"""Preview local probes against a section of the selected 3MF occurrence."""
import html
import numpy as np
from product_io import I, rigid, apply, require
from toolpath import Frame, probe


def section(tris,z):
    # Half-open plane through edges, two crossing points per intersected face.
    above = tris[:,:,2]>z
    mask = above!=np.roll(above,-1,axis=1)
    a = tris[mask]
    b = np.roll(tris,-1,axis=1)[mask]
    points = a[:,:2]+(b[:,:2]-a[:,:2])*((z-a[:,2])/(b[:,2]-a[:,2]))[:,None]
    return points.reshape(-1,2,2)


def contains(lines,p):
    x,y = p
    a,b = lines.transpose(1,0,2)
    mask = (a[:,1]>y)!=(b[:,1]>y)
    a,b = a[mask],b[mask]
    return bool(np.count_nonzero(a[:,0]+(b[:,0]-a[:,0])*(y-a[:,1])/(b[:,1]-a[:,1])>x)%2)


def orientation(a,b,c):
    v,w = b-a,c-a
    return v[...,0]*w[...,1]-v[...,1]*w[...,0]


def check(lines,points):
    if not len(lines):
        return "missing_section"
    p = np.array(points,dtype=float)
    a,b = lines.transpose(1,0,2)
    lo,hi = lines.min((0,1)),lines.max((0,1))
    if (p<lo).any() or (p>hi).any():
        return "outside"
    if len(p)==2:
        sides = [(p[0],p[1])]
    else:
        o,u,v = p
        w = u+v-o
        sides = [(o,u),(u,w),(w,v),(v,o)]
        d = np.stack((u-o,v-o))
        local = (a-o)@d.T/np.sum(d*d,axis=1)
        if ((local>=0)&(local<=1)).all(axis=1).any():
            return "boundary"
    for s,t in sides:
        cross = ((orientation(s,t,a)*orientation(s,t,b)<=0)&
                 (orientation(a,b,s)*orientation(a,b,t)<=0)&
                 (np.maximum(a,b)>=np.minimum(s,t)).all(1)&
                 (np.minimum(a,b)<=np.maximum(s,t)).all(1))
        if cross.any():
            return "boundary"
    return "solid" if contains(lines,p[0]) else "void"


def preview(lines,xy,old):
    pts = np.vstack([np.asarray(xy),np.asarray(old or xy)])
    lo,hi = pts.min(0)-3,pts.max(0)+3
    scale = max(hi-lo)
    x,y = (lo+hi-scale)/2
    def coords(p):
        return f"{p[0]:.6f},{-p[1]:.6f}"
    parts = [f'<svg viewBox="{x} {-y-scale} {scale} {scale}" width="330" height="330" style="background:#eff4f8">',
             f'<g stroke-width="{scale/260}" fill="none">']
    path = "".join("M"+coords(a)+"L"+coords(b) for a,b in lines)
    parts.append(f'<path d="{path}" stroke="#344155"/>')
    for points,color in [(old,"#ce5333"),(xy,"#007c70")]:
        if not points:
            continue
        p = list(np.array(points))
        if len(p)==3:
            p = [p[0],p[1],p[1]+p[2]-p[0],p[2],p[0]]
        points_text = " ".join(map(coords,p))
        parts.append(f'<polyline points="{points_text}" stroke="{color}" stroke-width="{scale/100}"/>')
    return "".join(parts)+"</g></svg>"


def project(spec,row,mesh):
    required = {"id","feature","target","frame","kind","family","points","layers"}
    require(set(spec)-{"previous","origin"}==required and isinstance(spec["feature"],str)
            and spec["feature"].strip(),"Нужен именованный признак")
    require(spec["frame"] in ("step","mesh"),"Выберите систему step или mesh")
    m = rigid(row["mesh_to_bed"])
    if spec["frame"]=="step":
        require("step_to_mesh" in row,"Нет привязки STEP")
        m = m@rigid(row["step_to_mesh"])
    m = m@rigid(spec.get("origin",I))
    require(abs(m[2,2])>1-1e-8,"Ось признака должна быть перпендикулярна столу")
    card = {k:spec[k] for k in ("id","kind","family","points")}
    require(isinstance(spec["layers"],list) and all(len(p)==3 and type(p[2]) in (float,int)
            and np.isfinite(p[2]) for p in spec["layers"]),"Нужны номер слоя, Z и Z сечения")
    card["layers"] = [p[:2] for p in spec["layers"]]
    xy = probe(card,Frame(m.tolist()))
    card["points"] = [p+[0] for p in xy]
    old = spec.get("previous")
    if old is not None:
        require(set(old)=={"bed_xy","family","reason"} and isinstance(old["reason"],str)
                and old["reason"].strip(),"Нужны координаты и причина переноса")
        probe(dict(card,points=[p+[0] for p in old["bed_xy"]],family=old["family"]),Frame(I.tolist()))
    rows,views = [],[]
    bed = apply(rigid(row["mesh_to_bed"]),mesh)
    for n,z,plane in spec["layers"]:
        lines = section(bed,plane)
        state = check(lines,xy)
        before = old["bed_xy"] if old else None
        outcome = state==("solid" if card["kind"]=="cover" else "void")
        rows.append(dict(id=spec["id"],feature=spec["feature"],target=row["id"],layer=n,z_mm=z,
                         section_mm=plane,bed_xy=xy,frame_to_bed=m.tolist(),section=state,
                         previous=old,previous_section=check(lines,before) if old else None,ok=outcome))
        title = html.escape(f"{spec['feature']} · {row['id']} · {n} · Z {z} · сечение {plane} мм · {state}")
        views.append("<figure><figcaption>"+title+"</figcaption>"+preview(lines,xy,before)+"</figure>")
    return rows,views,card

"""Independent mesh and STEP metrics in the declared local printing frame."""
import math
from engineering import MESH_DEGENERATE, MESH_OPEN, MESH_ORIENTATION
import numpy as np
from OCP.gp import gp_Trsf
from product_io import pc, cq, exact_box, triangulate, require


def box(tris):
    points = tris.reshape(-1,3)
    return np.r_[points.min(0),points.max(0)]


def volume(tris):
    a,b,c = (tris-tris[0,0]).transpose(1,0,2)
    return float(np.einsum("ij,ij->",a,np.cross(b,c))/6)


def shells(xyz):
    require(len(xyz)>0 and np.isfinite(xyz).all(),"Пустая сетка или неверные координаты")
    points,ids = np.unique(xyz.reshape(-1,3),axis=0,return_inverse=True)
    ids = ids.reshape(-1,3)
    a,b,c = xyz.transpose(1,0,2)
    require(np.all(np.linalg.norm(np.cross(b-a,c-a),axis=1)>1e-12),MESH_DEGENERATE)
    u,v = ids.ravel(),np.roll(ids,-1,axis=1).ravel()
    e = np.minimum(u,v)*len(points)+np.maximum(u,v)
    order = np.argsort(e)
    require(len(e)%2==0 and np.array_equal(e[order[::2]],e[order[1::2]]) and
            np.all(np.diff(e[order[::2]])>0), MESH_OPEN)
    require(np.array_equal(u[order[::2]],v[order[1::2]]), MESH_ORIENTATION)
    labels = np.arange(len(points))
    while True:
        p,q = labels[u],labels[v]
        if np.array_equal(p,q):
            break
        np.minimum.at(labels,np.maximum(p,q),np.minimum(p,q))
        labels = labels[labels]
    roots,labels = np.unique(labels,return_inverse=True)
    count = len(roots)
    require(count<=1000,"Слишком много оболочек")
    pieces = [xyz[labels[ids[:,0]]==i] for i in range(count)]
    require(all(volume(piece)>0 for piece in pieces),MESH_ORIENTATION)
    return pieces


def maximum(source,target,cap):
    index = pc.locator(target)
    point = [0.,0.,0.]
    cell,sub,d2 = pc.reference(0),pc.reference(0),pc.reference(0.)
    peak = 0.
    # Use the full mesh for STL to 3MF and a bounded sample for STEP tessellations.
    pts = np.vstack([np.unique(source.reshape(-1,3),axis=0),source.mean(axis=1)])
    if cap and len(pts)>cap:
        pts = pts[np.linspace(0,len(pts)-1,cap,dtype=int)]
    for p in pts:
        index.FindClosestPoint(p,point,cell,sub,d2)
        require(int(cell)>=0 and float(d2)>=0,"Сбой сравнения сеток")
        peak = max(peak,float(d2))
    return math.sqrt(peak),len(pts)


def compare(a,b,limits,bounds=None,vol=None):
    ref = volume(a) if vol is None else vol
    deltas = np.abs((box(a) if bounds is None else bounds)-box(b))
    cap = 12000 if bounds is not None else None
    # When all corresponding corners are close, the same convex coefficients
    # bound the distance anywhere in either triangle, including its interior.
    bound = float(np.linalg.norm(a-b,axis=2).max()) if not cap and a.shape==b.shape else None
    if bound is not None and bound<=limits["surface_mm"]:
        forward = reverse = bound
        n = m = 3*len(a)
        method = "paired_vertices_upper_bound"
    else:
        forward,n = maximum(a,b,cap)
        reverse,m = maximum(b,a,cap)
        method = "bidirectional_samples"
    actual = volume(b)
    result = dict(bounds_mm=float(deltas.max()),volume_relative=abs(actual/ref-1),volume_delta_mm3=actual-ref,
                  forward_mm=forward,reverse_mm=reverse,samples=[n,m],method=method)
    result["surface_mm"] = max(result["forward_mm"],result["reverse_mm"])
    result["exceeded"] = [k for k in limits if result[k]>limits[k]+1e-10]
    return result


def compare_step(solids, matrix, pieces, limits):
    tr = gp_Trsf()
    tr.SetValues(*matrix[:3,:].ravel().tolist())
    moved = [s.moved(cq.Location(tr)) for s in solids]
    boxes = np.array([box(p) for p in pieces])
    result = []
    used = set()
    for i,s in enumerate(moved,1):
        bounds = exact_box(s)
        scores = np.max(np.abs(boxes-bounds),axis=1)
        nearest = np.flatnonzero(np.abs(scores-scores.min())<1e-8)
        row = dict(body=i,volume_mm3=s.Volume(),bounds=bounds.tolist())
        if len(nearest)==1 and int(nearest[0]) not in used:
            k = int(nearest[0])
            used.add(k)
            row.update(shell=k+1,metrics=compare(triangulate(s),pieces[k],limits,bounds,s.Volume()))
        result.append(row)
    return result

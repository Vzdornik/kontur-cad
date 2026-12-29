"""Independent check of a staged single-body part. Dimensions in mm."""
import argparse
import collections
import hashlib
import json
import math
import re
from pathlib import Path
import struct
import tempfile
from importlib.metadata import version

import cadquery as cq
import ezdxf
import numpy as np


def require(ok, label):
    if not ok:
        raise ValueError(label)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def near(values, reference, tol=.01):
    return len(values) == len(reference) and all(abs(x-y) <= tol for x,y in zip(values,reference))


def bounds(shape):
    b=shape.BoundingBox()
    return [b.xmin,b.ymin,b.zmin,b.xmax,b.ymax,b.zmax]


def mesh(path, box, volume):
    data=path.read_bytes()
    count=struct.unpack_from('<I',data,80)[0]
    require(count>0 and len(data)==84+50*count,'STL binary size')
    dt=np.dtype([('normal','<f4',3),('xyz','<f4',(3,3)),('attr','<u2')])
    xyz=np.frombuffer(data,dtype=dt,offset=84)['xyz'].astype(float)
    require(np.isfinite(xyz).all(),'non-finite vertex')
    vertices=xyz.reshape(-1,3)
    actual=[*vertices.min(axis=0),*vertices.max(axis=0)]
    a,b,c=xyz.transpose(1,0,2)
    require((np.linalg.norm(np.cross(b-a,c-a),axis=1)>0).all(),'degenerate facet')
    edges=collections.Counter()
    for triangle in xyz:
        p,q,r=map(tuple,triangle)
        edges.update([(p,q),(q,r),(r,p)])
    closed=all(n==1 and edges[(v,u)]==1 for (u,v),n in edges.items())
    measured=float(np.sum(np.einsum('ij,ij->i',a,np.cross(b,c)))/6)
    max_edge=float(np.linalg.norm(xyz-np.roll(xyz,1,axis=1),axis=2).max())
    delta=abs(measured-volume)/volume
    return dict(triangles=count,volume_mm3=measured,relative_error=delta,max_edge_mm=max_edge,
                closed_oriented=closed,bounds_mm=actual,sha256=sha(path),
                accepted=closed and near(actual,box) and delta<=.0001)


def plate_profile(solid,spec):
    # Only XY prisms with a rectangular exterior and straight circular bores.
    x,y,z,d=(spec[k] for k in ('LengthX','WidthY','HeightZ','BoreDia'))
    expected=sorted([u,v,d/2] for u,v in spec['centers'])
    require(near(bounds(solid),[0,0,0,x,y,z]),'plate bounds')
    planes=[f for f in solid.Faces() if f.geomType()=='PLANE']
    cylinders=[f for f in solid.Faces() if f.geomType()=='CYLINDER']
    require(len(planes)==6 and len(cylinders)==len(expected) and
            len(solid.Faces())==6+len(expected),'unsupported faces')
    require(all(abs(f.Area()-math.pi*d*z)<=math.pi*d*z*.0001 for f in cylinders),'cylinders')
    areas=[]
    for level in (.01*z,.5*z,.99*z):
        wires=cq.Workplane('XY').add(solid).section(level).wires().vals()
        require(len(wires)==len(expected)+1 and all(w.IsClosed() for w in wires),'loops')
        outer,*holes=sorted(wires,key=lambda w:cq.Face.makeFromWires(w).Area(),reverse=True)
        require(len(outer.Edges())==4 and all(e.geomType()=='LINE' for e in outer.Edges()),'outer')
        points=[(v.X,v.Y) for v in outer.Vertices()]
        corners=[(0,0),(x,0),(x,y),(0,y)]
        require(all(any(near(pt,ref) for pt in points) for ref in corners),'corners')
        circles=[]
        for w in holes:
            require(all(e.geomType()=='CIRCLE' for e in w.Edges()),'hole type')
            x1,y1,_,x2,y2,_=bounds(w)
            circles.append([(x1+x2)/2,(y1+y2)/2,(x2-x1)/2])
            require(abs(y2-y1-d)<=.01,'diameter')
        circles.sort()
        require(all(near(m,n,.005) for m,n in zip(circles,expected)),'hole centre or radius')
        area=cq.Face.makeFromWires(outer).Area()-sum(cq.Face.makeFromWires(w).Area() for w in holes)
        theoretical=x*y-math.pi*(d/2)**2*len(expected)
        require(abs(area-theoretical)<=theoretical*.0001,'area')
        areas.append([level,area])
        if level==.5*z:
            # Order measured corners counterclockwise in the part frame, viewed from +Z.
            profile=([min(points,key=lambda p:math.dist(p,ref)) for ref in corners],circles)
    return profile,areas


def dxf(path,profile,create):
    points,circles=profile
    if create:
        doc=ezdxf.new('R2010',units=ezdxf.units.MM)
        space=doc.modelspace()
        space.add_lwpolyline(points,close=True)
        for x,y,radius in circles:
            space.add_circle((x,y),radius)
        with path.open('xt',encoding='utf8') as stream:
            doc.write(stream)
    doc=ezdxf.readfile(path)
    require(doc.units==ezdxf.units.MM and not doc.audit().has_errors,'DXF units or syntax')
    space=doc.modelspace()
    outer,=space.query('LWPOLYLINE')
    require(outer.closed and len(outer)==4 and not outer.has_arc,'DXF exterior')
    require(all(near(a,b) for a,b in zip(outer.get_points('xy'),points)),'DXF orientation')
    holes=sorted([e.dxf.center.x,e.dxf.center.y,e.dxf.radius] for e in space.query('CIRCLE'))
    require(len(space)==1+len(holes) and len(holes)==len(circles) and
            all(near(a,b,.005) for a,b in zip(holes,circles)),'DXF circles')
    return dict(sha256=sha(path),corners_mm=points,holes_xy_radius_mm=holes)


def verify(folder,plate=None,derive=False):
    record=json.loads((folder/'native.json').read_text('utf8'))
    require(record['stage']=='awaiting_independent_check','unexpected stage')
    files=record['files']
    require(set(files) in ({'m3d','step'},{'m3d','step','stl'}),'file set')
    for ext,ref in files.items():
        path=folder/('part.'+ext)
        require(path.stat().st_size==ref['size'] and sha(path)==ref['sha256'],'hash '+ext)
    step=folder/'part.step'
    require(re.findall(rb'LENGTH_UNIT\(\).*?SI_UNIT\(([^)]*)\)',step.read_bytes())==[b'.MILLI.,.METRE.'],'STEP units')
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from stepdiff import validate_document
    validate_document(step.read_bytes())
    model=cq.importers.importStep(str(step))
    solids=model.solids().vals()
    require(len(solids)==1 and solids[0].isValid(),'STEP topology')
    solid=solids[0]
    volume=solid.Volume()
    box=bounds(solid)
    native=record['reopened']
    require(volume>0 and near(box,native['bounds']) and
            abs(native['volume']-volume)<=volume*.0001,'STEP vs M3D')
    result=dict(cadquery=version('cadquery'),ocp=version('cadquery-ocp'),ezdxf=version('ezdxf'),
                bounds_mm=box,volume_mm3=volume,valid_solids=1,step_sha256=sha(step))
    if 'stl' in files:
        result['native_stl']=mesh(folder/'part.stl',box,volume)
        fine=folder/'part-fine.stl'
        if derive:
            with tempfile.TemporaryDirectory() as tmp:
                out=Path(tmp)/'mesh.stl'
                require(solid.exportStl(str(out),tolerance=.005,angularTolerance=.05,
                                        relative=False,parallel=False),'mesh export')
                with fine.open('xb') as f:
                    f.write(out.read_bytes())
        result['fine_stl']=mesh(fine,box,volume)
        require(result['fine_stl']['accepted'],'fine STL outside tolerances')
    if plate is not None:
        profile,result['sections_z_area_mm']=plate_profile(solid,plate)
        result['dxf']=dxf(folder/'part.dxf',profile,derive)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--plate',type=Path,help='expected rectangular XY plate with through holes')
    parser.add_argument('--derive',action='store_true',help='create new fine STL and optional DXF, never replace')
    args=parser.parse_args()
    plate=json.loads(args.plate.read_text('utf8')) if args.plate else None
    print(json.dumps(verify(args.folder,plate,args.derive),indent=2))

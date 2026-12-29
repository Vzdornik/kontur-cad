"""Read local STEP occurrences, STL and single-model Core 3MF. Column vectors, mm."""
import io
import xml.etree.ElementTree as ET
import zipfile
import print_job
from engineering import rigid_rows

import numpy as np
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDF import TDF_LabelSequence, TDF_Label
from OCP.TDataStd import TDataStd_Name
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.BRepMesh import BRepMesh_IncrementalMesh
import printcheck as pc
from stepdiff import cq, require, IFSelect_RetDone, Strings, validate_document

CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
I = np.eye(4)
UNITS = dict(millimeter=1, micron=.001, centimeter=10, meter=1000, inch=25.4, foot=304.8)


def rigid(value):
    if isinstance(value, np.ndarray):
        require(value.dtype.kind in "iuf", "[MATRIX_NUMBER] Нужны числа")
        value = value.tolist()
    elif isinstance(value, (tuple, list)):
        value = [list(row) if isinstance(row, tuple) else row for row in value]
    rigid_rows(value, source='product')
    return np.asarray(value, dtype=float)


def apply(m, points):
    return np.asarray(points)@m[:3,:3].T + m[:3,3]


def matrix(loc):
    tr = loc.wrapped.Transformation()
    return rigid([[tr.Value(i,j) for j in range(1,5)] for i in range(1,4)]+[[0,0,0,1]])


def step(raw):
    validate_document(raw)
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    require(reader.ReadStream("product.step",io.BytesIO(raw))==IFSelect_RetDone,"Ошибка чтения STEP")
    base = reader.Reader()
    units = Strings()
    base.FileUnits(units,Strings(),Strings())
    require({units.Value(j+1).ToCString().lower() for j in range(units.Length())}=={"millimetre"},
            "Для STEP требуются явные единицы мм")
    model = base.Model()
    require(not model.GlobalCheck().NbFails() and not any(
        model.IsErrorEntity(i) and not model.Value(i).DynamicType().Name().startswith("StepVisual_")
        for i in range(1,model.NbEntities()+1)), "Повреждённая структура STEP")
    base.SetSystemLengthUnit(1.0)
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    expected=base.NbRootsForTransfer()
    require(expected>0 and reader.Transfer(doc) and reader.Reader().NbShapes()==expected,
            "Не все корни STEP перенесены")
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    result = {}

    def title(label):
        attr = TDataStd_Name()
        return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(),attr) else ""

    def walk(seq, prefix, parents, loc, depth):
        require(depth<=48,"Слишком глубокое дерево STEP")
        for i in range(1,seq.Length()+1):
            item = seq.Value(i)
            key = prefix+str(i)
            label = TDF_Label()
            if tool.GetReferredShape_s(item,label):
                here = loc*cq.Location(tool.GetLocation_s(item))
            else:
                label, here = item,loc
            name = title(label) or title(item)
            children = TDF_LabelSequence()
            if tool.GetComponents_s(label,children) and children.Length():
                walk(children,key+"/",parents+[name],here,depth+1)
                continue
            shape = tool.GetShape_s(label)
            require(not shape.IsNull(), "Нет формы STEP "+key)
            part = cq.Shape.cast(shape).moved(here)
            solids = part.Solids()
            require(solids and part.isValid() and all(s.Volume()>0 for s in solids),
                    "Нет валидных тел STEP "+key)
            result[key] = (dict(id=key,name=name,instance=title(item),parents=parents,
                                placement=matrix(here).tolist(),solids=len(solids)),solids)
    walk(roots,"",[],cq.Location(),0)
    require(result,"Нет компонентов STEP")
    return result


def exact_box(s):
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(s.wrapped,box,False,False)
    return np.array(box.Get())


def triangulate(s):
    BRepMesh_IncrementalMesh(s.wrapped,.002,False,.14,False)
    verts,faces = s.tessellate(.1)
    require(verts and faces,"Пустая триангуляция STEP")
    return np.asarray([p.toTuple() for p in verts])[np.asarray(faces)]


def xml(archive, name):
    info = archive.getinfo(name)
    require(info.file_size<=192*1024**2,"Слишком большая часть 3MF")
    data = archive.read(info).decode("utf-8-sig")
    require("<!DOCTYPE" not in data and "<!ENTITY" not in data and "\0" not in data,"Недопустимый XML")
    return ET.fromstring(data)


def placement(node, scale):
    require(not any(k.endswith("}path") for k in node.attrib),"Внешняя часть 3MF не поддержана")
    m = I.copy()
    if "transform" in node.attrib:
        m[:3,:] = np.asarray(node.get("transform").split(),dtype=float).reshape(4,3).T
    m[:3,3] *= scale
    return rigid(m)


def model3mf(raw, plate):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(len(archive.namelist())==len(set(archive.namelist())), "Повтор файла в 3MF")
        links = [e for e in xml(archive,"_rels/.rels") if e.get("Type","").endswith("/3dmodel")]
        require(len(links)==1 and links[0].get("TargetMode","Internal")=="Internal","Нужна одна внутренняя модель 3MF")
        target = links[0].get("Target").lstrip("/")
        require(".." not in target.split("/") and target.lower().endswith(".model"),"Неверный путь 3MF")
        root = print_job.resolve_model(archive,target,xml(archive,target))
    require(root.tag==CORE+"model" and not root.get("requiredextensions"),"Нужен Core 3MF")
    unit = root.get("unit","millimeter")
    scale = UNITS[unit]
    objects, colors, meshes, seen = {},{},{},set()
    for obj in root.find(CORE+"resources"):
        key = obj.get("id")
        require(key and key not in seen and key.isdecimal() and str(int(key))==key and int(key)>0,
                "Повтор или ошибка ID ресурса 3MF")
        seen.add(key)
        if obj.tag==CORE+"basematerials":
            colors[key] = [dict(name=b.get("name"),color=b.get("displaycolor")) for b in obj]
        elif obj.tag==CORE+"object":
            objects[key] = obj

    def mesh(obj):
        node = obj.find(CORE+"mesh")
        verts = np.array([[float(v.get(k)) for k in "xyz"] for v in node.find(CORE+"vertices")])*scale
        tris = node.find(CORE+"triangles")
        require(not any(set(t.attrib)&{"pid","p1","p2","p3"} for t in tris),
                "Не поддержаны свойства отдельных граней 3MF")
        ids = np.array([[int(t.get(k)) for k in ("v1","v2","v3")] for t in tris])
        require(len(ids)>0 and ids.min()>=0 and ids.max()<len(verts) and np.isfinite(verts).all(),
                "Некорректная сетка 3MF")
        return verts[ids]

    rows = []
    def walk(node, parent, chain, address, path, item):
        key = node.get("objectid")
        require(key in objects and key not in chain and len(chain)<48 and len(rows)<10000,
                "Цикл, отсутствующий объект или превышен лимит 3MF")
        obj = objects[key]
        require(obj.get("type","model")=="model","Ожидается модель 3MF")
        here = placement(node,scale)
        world = parent@here
        frames = path+[dict(object=key,name=obj.get("name"),matrix=here.tolist())]
        nodes = [e for e in obj if e.tag in (CORE+"mesh",CORE+"components")]
        require(len(nodes)==1,"Нет однозначной геометрии 3MF")
        if nodes[0].tag==CORE+"components":
            children = nodes[0].findall(CORE+"component")
            require(children,"Пустой состав 3MF")
            for i,child in enumerate(children,1):
                walk(child,world,chain+[key],address+"/"+str(i),frames,item)
            return
        if key not in meshes:
            meshes[key] = mesh(obj)
        appearance = None
        if "pid" in obj.attrib or "pindex" in obj.attrib:
            idx = int(obj.get("pindex"))
            require(idx>=0 and obj.get("pid") in colors,"Неизвестное свойство 3MF")
            appearance = colors[obj.get("pid")][idx]
        rows.append((dict(id=plate+"#"+address,plate=plate,item=item,unit=unit,object=key,
                          name=obj.get("name",""),appearance=appearance,frames=frames,
                          mesh_to_bed=world.tolist()),meshes[key]))

    for i,node in enumerate(root.find(CORE+"build").findall(CORE+"item"),1):
        require(node.get("printable","true") in ("true","1"),"Непечатаемая позиция 3MF")
        walk(node,I,[],str(i),[],plate+"#"+str(i))
    require(rows,"Нет позиций на столе")
    return rows

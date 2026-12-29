"""Read local slicer packages in memory, without extracting names or invoking external tools."""
import hashlib
import io
from engineering import read_json
import json
from pathlib import PurePosixPath
import re
import xml.etree.ElementTree as ET
import zipfile

CORE='{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}'
PROD='{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}'
PLATE=re.compile(r'Metadata/plate_([1-9][0-9]*)\.gcode',re.I)
MAX=192*1024**2


def check(ok,why):
    if not ok:
        raise ValueError(why)


def safe(name):
    check(name and ':' not in name and '\\' not in name and not name.startswith('/') and
          all(v not in ('','.','..') for v in name.split('/')),'Недопустимый путь внутри 3MF')
    return name


def validate(z):
    entries=z.infolist()
    check(len(entries)<=8192 and sum(x.file_size for x in entries)<=768*1024**2,'Слишком большой архив 3MF')
    names=set()
    for x in entries:
        name=safe(x.filename.rstrip('/')).casefold()
        check(name not in names and not x.flag_bits&1,'Повтор или зашифрованная часть 3MF')
        check(x.file_size<=MAX,'Слишком большая часть 3MF')
        names.add(name)


def xml(z,name):
    text=z.read(name).decode('utf-8-sig')
    check('<!DOCTYPE' not in text and '<!ENTITY' not in text and '\0' not in text,'Недопустимый XML')
    return ET.fromstring(text)


def data(node):
    return {v.get('key'):v.get('value') for v in node.findall('metadata')}


def plates(z):
    found={}
    for name in z.namelist():
        m=PLATE.fullmatch(name)
        if m:
            found[int(m[1])]=name
        elif name.lower().endswith('.gcode'):
            raise ValueError('Неизвестный путь G-кода в 3MF')
    return found


def select(raw,plate=None):
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        check(plate is None,'Стол задаётся только для 3MF')
        return raw,None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        validate(z)
        files=plates(z)
        check(files,'В проекте нет готовой нарезки')
        if plate is None:
            check(len(files)==1,'В архиве несколько столов. Укажите номер plate')
            plate=next(iter(files))
        check(type(plate) is int and plate in files,'Нет выбранного стола')
        name=files[plate]
        body=z.read(name)
        md5=next((k for k in z.namelist() if k.casefold()==(name+'.md5').casefold()),None)
        if md5 is not None:
            check(hashlib.md5(body,usedforsecurity=False).hexdigest()==z.read(md5).decode('ascii').strip().lower(),
                  'Не совпадает контрольная сумма G-кода внутри 3MF')
        return body,dict(plate=plate,available=sorted(files),file=name,checksum_verified=md5 in z.namelist(),
                         payload_sha256=hashlib.sha256(body).hexdigest())


def project(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        validate(z)
        jobs=plates(z)
        out=dict(plates=[],sliced=sorted(jobs),model_parts=0,instances=0,settings={},application=None)
        members=z.namelist()
        if 'Metadata/project_settings.config' in members:
            cfg=read_json(z.read('Metadata/project_settings.config'))
            check(isinstance(cfg,dict),'Некорректные настройки проекта')
            for k in ('printer_model','printer_settings_id','nozzle_diameter','layer_height','gcode_flavor','filament_type'):
                if k in cfg:
                    value=cfg[k]
                    out['settings'][k]=(', '.join(map(str,value)) if isinstance(value,list) else str(value))[:160]
        if 'Metadata/model_settings.config' in members:
            config=xml(z,'Metadata/model_settings.config')
            for plate in config.findall('plate'):
                tags=data(plate)
                objects=[data(v).get('object_id') for v in plate.findall('model_instance')]
                out['plates'].append(dict(id=tags.get('plater_id',tags.get('plate_id')),name=tags.get('plater_name',''),objects=objects))
        if '_rels/.rels' in members:
            links=[e for e in xml(z,'_rels/.rels') if e.get('Type','').endswith('/3dmodel')]
            if links:
                check(len(links)==1 and links[0].get('TargetMode','Internal')=='Internal','Неверная связь корня 3MF')
                target=safe(links[0].get('Target','').removeprefix('/'))
                root=xml(z,target)
                check(root.tag==CORE+'model','Неизвестная модель 3MF')
                out['application']=next((v.text for v in root.findall(CORE+'metadata') if v.get('name')=='Application'),None)
                out['instances']=len(root.findall(CORE+'build/'+CORE+'item'))
                out['model_parts']=sum(n.lower().endswith('.model') for n in members)
                for node in root.iter():
                    if PROD+'path' in node.attrib:
                        check(safe(node.get(PROD+'path').removeprefix('/')) in members,'Нет вложенной части 3MF')
        check(jobs or out['instances'],'Нет сборки или G-кода в архиве')
        return out


def resolve_model(z,target,root):
    """Expand linked production components. Local IDs are scoped to their model part."""
    validate(z)
    check(root.tag==CORE+'model','Нет модели Core 3MF')
    resources=root.find(CORE+'resources')
    check(resources is not None,'Нет ресурсов 3MF')
    docs={target:root}
    table={}
    visiting=set()
    unit=root.get('unit','millimeter')
    names={}
    if 'Metadata/model_settings.config' in z.namelist():
        settings=xml(z,'Metadata/model_settings.config')
        for obj in settings.findall('object'):
            for part in obj.findall('part'):
                if part.get('subtype','normal_part')!='normal_part':
                    raise ValueError('В 3MF есть модификатор, требуется проверка в слайсере')
            names[obj.get('id')]=data(obj).get('name')
    for el in resources:
        if el.tag==CORE+'object' and not el.get('name') and names.get(el.get('id')):
            el.set('name',names[el.get('id')])
    nextid=max([0]+[int(el.get('id')) for el in resources])
    def resolve(name,depth):
        nonlocal nextid
        check(depth<=32 and name not in visiting,'Цикл вложенных моделей 3MF')
        if name in table:
            return table[name]
        visiting.add(name)
        doc=docs[name] if name in docs else xml(z,name)
        check(doc.tag==CORE+'model' and doc.get('unit','millimeter')==unit and
              set(doc.get('requiredextensions','').split())<={'p'},'Единицы или расширения модели не поддержаны')
        doc.attrib.pop('requiredextensions',None)
        ids={}
        check(doc.find(CORE+'resources') is not None,'Нет ресурсов вложенной модели')
        for el in list(doc.find(CORE+'resources')):
            key=el.get('id')
            check(key and re.fullmatch(r'[1-9][0-9]*',key) and key not in ids,'Недопустимый ID части')
            if name==target:
                ids[key]=key
            else:
                check(el.tag==CORE+'object' and 'pid' not in el.attrib,'Внешний материал требует отдельной проверки')
                nextid+=1
                ids[key]=str(nextid)
                el.set('id',str(nextid))
                resources.append(el)
        nodes=list(doc.iter(CORE+'component'))+list(doc.iter(CORE+'item'))
        for el in nodes:
            path=el.attrib.pop(PROD+'path',None)
            mapping=ids
            if path is not None:
                part=safe(path.removeprefix('/'))
                check(part.lower().endswith('.model'),'Неверный тип вложенной модели')
                meta=PurePosixPath(name)
                rel=(meta.parent/'_rels'/(meta.name+'.rels')).as_posix()
                links=[x for x in xml(z,rel) if x.get('TargetMode','Internal')=='Internal' and
                       x.get('Type','').endswith('/3dmodel') and x.get('Target','').removeprefix('/')==part]
                check(len(links)==1,'Нет однозначной внутренней связи 3MF')
                mapping=resolve(part,depth+1)
            key=el.get('objectid')
            check(key in mapping,'Нет объекта компонента')
            el.set('objectid',mapping[key])
        visiting.remove(name)
        table[name]=ids
        return ids
    resolve(target,0)
    return root

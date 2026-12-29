"""Verify flat, single-level STEP + KOMPAS v24 deliveries. Never opens CAD."""
import argparse
from collections import Counter
import csv
import hashlib
import html
import io
import json
import math
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"kompas")]
from engineering import read_json, unique
import stepdiff as sd
import geometry94 as geo

VERSION = "0.2.0"
PASS, FAIL, UNKNOWN = "pass", "fail", "unverified"
CODES = {PASS: 0, FAIL: 1, UNKNOWN: 2}
LABEL = {PASS: "Прошло", FAIL: "Нарушено", UNKNOWN: "Не проверено"}
MB = 1024*1024


def digest(b):
    return hashlib.sha256(b).hexdigest()


def safe(name):
    return (isinstance(name, str) and name not in ("", ".", "..") and
            not re.search(r'[\\/:*?"<>|\x00-\x1f]', name) and not name.endswith((" ", ".")) and
            not PureWindowsPath(name).is_reserved())


def load(path):
    return read_json(Path(path).read_bytes())


def validate(plan):
    check = sd.require
    def sha(v):
        return isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
    def vector(v):
        return len(v) == 3 and all(type(x) in (float, int) and math.isfinite(x) for x in v)
    files = plan["files"]
    check(isinstance(files, dict) and files and sha(plan["archive"]), "Нужны внешние контрольные суммы")
    check(all(safe(k) and sha(v) for k,v in files.items()) and
          len({k.casefold() for k in files}) == len(files), "Недопустимый список файлов")
    check(len([n for n in files if n.endswith(".a3d")]) == 1, "Ожидается одна A3D")
    parts = {n[:-4] for n in files if n.endswith(".m3d")}
    check(parts and all(p+".step" in files for p in parts), "Каждой M3D нужен STEP")
    poses = plan["assemblies"]
    check(poses and set(poses) == {n for n in files if n.endswith(".step")} -
          {n+".step" for n in parts}, "Нужны размещения для каждого STEP сборки")
    counts = None
    for items in poses.values():
        for item in items:
            check(set(item) <= {"part","origin","rotations"} and vector(item["origin"]) and
                  all(vector(axis) and any(axis) and type(angle) in (float,int) and math.isfinite(angle)
                      for axis,angle in item.get("rotations", [])), "Некорректное размещение")
        c = Counter(item["part"] for item in items)
        check(set(c) == parts and (counts is None or c == counts), "Несогласованный состав по положениям")
        counts = c
    panels = plan.get("panels", [])
    check(len(panels)==len(set(panels)) and set(panels)<=parts and
          bool(panels)==("panels.csv" in files), "Уточните состав panels.csv")
    return counts


def metadata(raw):
    """Known v24 XML records only. Calculated self-path is not an occurrence."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        def entry(name):
            sd.require(z.namelist().count(name)==1 and z.getinfo(name).file_size <= 8*MB,
                       "Недоступны метаданные "+name)
            value = z.read(name).decode("utf-16")
            sd.require("<!" not in value, "Неподдерживаемая разметка")
            return value
        sources = entry("Sources")
        # Sources is a sequence of fragments with tags starting in digits.
        sources = re.sub(r"^<\?xml[^?]*\?>", "", sources)
        root = ET.fromstring("<root>"+re.sub(r"<(/?)(?=3d_)", r"<\1k", sources)+"</root>")
        paths = []
        for obj in root:
            sd.require(obj.tag=="source" and len(obj.findall("path"))==1 and
                       not obj.findtext("embPath"), "Неизвестный вид зависимости")
            paths.append(obj.findtext("path"))
        tree = ET.fromstring(entry("MetaProductInfo"))
        sd.require(tree.tag=="document" and tree.get("version","").startswith("24."), "Ожидается v24")
        refs = tree.findall("./product/infObject/document/property[@id='fullFileName']")
        matches = tree.findall(".//property[@id='fullFileName']")
        own = tree.findall("./product/document/property[@id='fullFileName'][@calc='true']")
        sd.require(len(own)==1 and len(matches)==len(refs)+1, "Неизвестная структура ссылок")
        return paths, [ref.attrib["value"] for ref in refs]


def read_members(raw, expected):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        sd.require(len(infos)<=1000 and sum(i.file_size for i in infos)<=256*MB, "Слишком большой комплект")
        seen, data = set(), {}
        for i in infos:
            name = i.orig_filename
            mode = stat.S_IFMT(i.external_attr >> 16)
            sd.require(safe(name) and name==i.filename and name.casefold() not in seen and
                       mode in (0,stat.S_IFREG) and not i.flag_bits & 1 and i.file_size<=64*MB,
                       "Недопустимый путь, дубликат, тип или размер файла в ZIP")
            seen.add(name.casefold())
            data[name] = z.read(i) if name in expected else None
        return data


def statuses(rows):
    return next((s for s in (FAIL, UNKNOWN) if any(r["status"]==s for r in rows)), PASS)


def solids(file):
    shape, info = sd.read_shape(file)
    def split(obj):
        if obj.ShapeType()=="Solid":
            sd.describe(obj)
            yield obj
        else:
            sd.require(obj.ShapeType()=="Compound" and list(obj), "Неподдерживаемый объект в STEP")
            for child in obj:
                yield from split(child)
    return list(split(shape)), info["style_issues"]


class Audit:
    def __init__(self, plan):
        self.plan = plan
        self.counts = validate(plan)
        self.native = next(n for n in plan["files"] if n.endswith(".a3d"))
        self.bom = {p+".m3d":n for p,n in self.counts.items()}
        self.rows = []
        self.data = dict(version=VERSION, python=sys.version.split()[0], cadquery=sd.cq.__version__,
                         ocp=sd.OCP.__version__, bom=self.bom, checks=self.rows, styles={}, geometry={},
                         expected_archive=plan["archive"], plan_sha256=digest(json.dumps(
                             plan, sort_keys=True, allow_nan=False).encode()))

    def row(self, code, name, status, detail, **values):
        self.rows.append(dict(code=code, file=name, status=status, detail=detail, **values))

    def compare(self, code, name, expected, actual, detail):
        self.row(code,name,PASS if expected==actual else FAIL,detail,expected=expected,actual=actual)

    def dependencies(self, name, raw):
        sources, refs = metadata(raw)
        is_main = name==self.native
        expected = self.bom if is_main else {}
        for values,code,target in [(sources,"sources",dict.fromkeys(expected,1)),(refs,"occurrences",expected)]:
            invalid = [PureWindowsPath(p).name for p in values if not safe(p)]
            if invalid:
                label = "Sources" if code=="sources" else "MetaProductInfo"
                self.row(code,name,FAIL,label+" · ссылка за пределы плоского комплекта или недопустимое имя — "+
                         ", ".join(invalid))
            else:
                self.compare(code,name,target,dict(Counter(values)),
                             "Список источников" if code=="sources" else "Количество вхождений в метаданных")

    def panels(self, raw):
        table = csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=";")
        sd.require(next(table)[:2]==["Деталь","Шт"], "Неизвестная таблица")
        actual = {}
        for line in table:
            sd.require(line[0] not in actual and int(line[1])>0, "Повтор или неверное количество")
            actual[line[0]] = int(line[1])
        self.compare("panels","panels.csv",{n:self.counts[n] for n in self.plan["panels"]},
                     actual,"Кратность панелей по таблице")

    def assembly(self, file, items, parts):
        name = file.name
        bodies, self.data["styles"][name] = solids(file)
        self.compare("count",name,len(items),len(bodies),"Число тел в STEP сборки")
        boxes = [sd.bounds(s) for s in bodies]
        remaining = set(range(len(bodies)))
        results = []
        self.data["geometry"][name] = results
        for index,item in enumerate(items,1):
            part=item["part"]
            record=dict(part=part, index=index, origin=item["origin"])
            results.append(record)
            if part not in parts:
                record.update(status=UNKNOWN,detail="Нет проверяемого STEP детали")
                continue
            ref=geo.placed(parts[part],item)
            box=sd.bounds(ref)
            matches=[]
            for j in sorted(remaining):
                if not geo.near(box,boxes[j],.001):
                    continue
                stats,_=sd.differences(ref,bodies[j])
                if stats["equal_within_tolerance"]:
                    matches.append((j,stats["symmetric_mm3"]))
            if len(matches)==1:
                j,delta=matches[0]
                remaining.remove(j)
                record.update(status=PASS,body=j+1,delta_mm3=delta)
            elif matches:
                record.update(status=UNKNOWN,detail="Несколько совпадений")
            else:
                record.update(status=FAIL,detail="Нет тела нужной формы на заданном месте")
        matched=sum(r["status"]==PASS for r in results)
        missing=[r["part"]+" №"+str(r["index"]) for r in results if r["status"]!=PASS]
        self.row("placement",name,statuses(results),f"Совпало {matched} из {len(items)}"+
                 (". Проверить " + ", ".join(missing) if missing else ""),
                 unmatched_bodies=sorted(i+1 for i in remaining))

    def package(self, raw, folder):
        files = self.plan["files"]
        data=read_members(raw,files)
        self.compare("inventory","ZIP",sorted(files),sorted(data),"Состав архива")
        for extra in sorted(set(data)-set(files)):
            self.row("extra",extra,FAIL,"Лишний файл")
        parts = {}
        for name,expected in files.items():
            b=data.get(name)
            if b is None:
                self.row("missing",name,FAIL,"Отсутствует в архиве")
                continue
            self.compare("revision",name,expected,digest(b),"SHA-256 файла по внешней ведомости")
            try:
                if name.endswith((".a3d",".m3d")):
                    self.dependencies(name,b)
                elif name=="panels.csv":
                    self.panels(b)
                elif name.endswith(".step"):
                    path=folder/name
                    path.write_bytes(b)
                    if name not in self.plan["assemblies"]:
                        obj,info=sd.read_step(path)
                        self.data["styles"][name]=info["style_issues"]
                        parts[name[:-5]]=obj
                        self.row("part",name,PASS,"Одно замкнутое тело, мм")
            except Exception as exc:
                self.row("read",name,UNKNOWN,f"Не удалось подтвердить содержимое ({exc})")
        for name,items in self.plan["assemblies"].items():
            if name in data:
                try:
                    self.assembly(folder/name,items,parts)
                except Exception as exc:
                    self.row("placement",name,UNKNOWN,f"Ошибка измерения STEP ({exc})")

    def runtime(self, probe):
        if not probe:
            self.row("native",self.native,UNKNOWN,"Нет наблюдения после переноса")
            return
        if not (probe.get("archive")==self.data["archive"] and probe.get("assembly")==self.native
                and probe.get("readonly") is True and probe.get("unchanged") is True
                and re.fullmatch("[a-f0-9]{32}",probe.get("copy",""))):
            self.row("native",self.native,UNKNOWN,"Протокол КОМПАСа не подтверждён для этого ZIP")
            return
        rows=probe["occurrences"]
        self.data["copy"]=probe["copy"]
        self.compare("native_count",self.native,self.bom,dict(Counter(r["component"] for r in rows)),
                     "Количество вхождений в открытой A3D")
        for i,r in enumerate(rows,1):
            ok=(r["inside"] is True and r["sourceMatches"] is True and r["valid"] is True and
                r["load"]=="ksLCompletely" and r["detail"] is True and r["dummy"] is False
                and r["embedded"] is False)
            if ok:
                detail="Источник открыт из новой папки"
            elif r["inside"] is not True:
                detail="КОМПАС указал источник вне папки передачи"
            elif r["sourceMatches"] is not True:
                detail="Путь источника при открытии не подтверждён"
            else:
                detail="Нарушение загрузки или типа компонента"
            self.row("native",r["component"],PASS if ok else FAIL,f"№{i} · "+detail,observation=r)

    def run(self, file, probe=None):
        self.data.update(file=Path(file).name,archive=None)
        try:
            sd.require(Path(file).stat().st_size<=128*MB,"ZIP превышает 128 МиБ")
            raw=Path(file).read_bytes()
            self.data["archive"]=digest(raw)
            self.compare("archive","ZIP",self.plan["archive"],self.data["archive"],"SHA-256 архива")
            with tempfile.TemporaryDirectory() as tmp:
                self.package(raw, Path(tmp))
        except (ValueError,zipfile.BadZipFile,RuntimeError,EOFError) as exc:
            self.row("archive_read","ZIP",FAIL,f"Комплект отклонён ({exc})")
        except Exception as exc:
            self.row("archive_read","ZIP",UNKNOWN,f"Сбой чтения ({exc})")
        self.data["package_status"]=statuses(self.rows)
        start=len(self.rows)
        try:
            self.runtime(probe)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            self.row("native",self.native,UNKNOWN,f"Неполный протокол ({exc})")
        self.data["native_status"]=statuses(self.rows[start:])
        self.data["status"]=statuses(self.rows)
        return self.data


def render(d):
    def esc(text):
        return html.escape(str(text))
    def tag(s):
        return '<b class="'+s+'">'+LABEL[s]+'</b>'
    rows=[]
    for r in sorted(d["checks"],key=lambda r:[FAIL,UNKNOWN,PASS].index(r["status"])):
        extra=""
        if r["status"]!=PASS:
            for field,title in [("expected","По плану"),("actual","В комплекте"),("observation","Измерено")]:
                if field in r:
                    extra+="<div>"+title+" · "+esc(r[field])+"</div>"
        rows.append(f'<tr><td>{esc(r["file"])}</td><td>{esc(r["detail"])}{extra}</td><td>{tag(r["status"])}</td></tr>')
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Передача сборки · {esc(d['file'])}</title><style>
body{{margin:4% auto;padding:0 4%;max-width:1060px;font:16px/1.6 Segoe UI,sans-serif;color:#193446;overflow-wrap:anywhere}}
b{{padding:4px 10px;border-radius:6px;display:inline-block}}.pass{{background:#dcf6ec;color:#075c42}}
.fail{{background:#ffe5df;color:#952213}}.unverified{{background:#fff1ce;color:#81510b}}
td{{border-top:1px solid #d5e0e5;padding:9px;vertical-align:top}}table{{width:100%;border-collapse:collapse;table-layout:fixed}}
td:nth-child(2){{width:55%}}div,code{{font-size:13px}}small{{letter-spacing:2px}}
@media(max-width:600px){{td{{display:block;border:0;padding:4px}}td:nth-child(2){{width:auto}}tr{{display:block;border-top:1px solid #ccc;padding:8px 0}}}}
</style><small>КОНТУР / ПЕРЕДАЧА СБОРКИ</small><h1>{esc(d['file'])} {tag(d['status'])}</h1>
<p>Архив и геометрия {tag(d['package_status'])} &nbsp; Открытие в КОМПАСе {tag(d['native_status'])}</p>
<p>{' · '.join(esc(p)+' × '+str(q) for p,q in d['bom'].items())}</p>
<code>SHA-256 ZIP · {esc(d['archive'])}</code>
<p>Проверено в пределах ведомости. Состояние ссылок относится к указанной пробе переноса на этом ПК.</p>
<table>{''.join(rows)}</table></html>"""


def save(result, out):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    (out/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    (out/"report.html").write_text(render(result),encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description="Контур · Проверка передачи сборки")
    parser.add_argument("archive",type=Path)
    parser.add_argument("--plan",type=Path,required=True)
    parser.add_argument("--probe",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    try:
        result=Audit(load(args.plan)).run(args.archive, load(args.probe) if args.probe else None)
        save(result,args.out)
        code = CODES[result["status"]]
        summary = dict(status=result["status"],report=str(args.out/"report.json"),
                       package=result["package_status"],native=result["native_status"])
    except Exception as exc:
        code, summary = 3, dict(status="error",reason=str(exc))
    summary.update(scope="assembly_transfer",code=code,version=VERSION,
                   decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())

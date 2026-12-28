"""Manufacturing and purchasing views of one verified, flat assembly."""
from collections import Counter
import csv
from html import escape
import io
import json
import math
from pathlib import Path
import tempfile

import handoff as ho
from stepdiff import require

LABEL = {"make":"Изготовить", "print":"Напечатать", "buy":"Купить"}


def label(text):
    require(isinstance(text,str) and text and text.strip()==text and text[0] not in "=+-@" and
            not any(ord(c)<32 or c in "\ufeff\u200b" for c in text), "Недопустимый текст для ведомости")
    return text


def validate_pose(p):
    def vec(x):
        return isinstance(x,list) and len(x)==3 and all(type(n) in (float,int) and math.isfinite(n) for n in x)
    require(isinstance(p,dict) and set(p)=={"origin","rotations"} and vec(p["origin"]) and
            isinstance(p["rotations"],list), "Нужны перенос и список поворотов печатной единицы")
    for rotation in p["rotations"]:
        require(isinstance(rotation,list) and len(rotation)==2 and vec(rotation[0]) and
                0<math.hypot(*rotation[0])<math.inf and type(rotation[1]) in (float,int) and
                math.isfinite(rotation[1]), "Некорректный поворот")


def validate(card,plan,plan_hash):
    require(isinstance(card,dict) and set(card)=={"archive","plan_sha256","pose","positions"}
            and card["archive"]==plan["archive"] and card["plan_sha256"]==plan_hash,
            "Карта состава не относится к этому архиву или плану")
    pose = card["pose"]
    require(isinstance(pose,str) and pose in plan["assemblies"],"Нет указанного положения сборки")
    items = plan["assemblies"][pose]
    require(isinstance(card["positions"],list) and card["positions"],"Нет позиций")
    seen,sku,assigned,prints = set(),set(),set(),set()
    for pos in card["positions"]:
        kind = pos["kind"]
        require(kind in LABEL,"Неизвестный способ получения")
        fields = {"id","name","kind","parts","units"} | {
            "make":set(),"buy":{"sku"},"print":{"step","sha256"}}[kind]
        require(set(pos)==fields,"Лишнее или пропущенное поле позиции. Количество вычисляется по вхождениям")
        key = label(pos["id"]).casefold()
        require(key not in seen,"Повтор ID позиции")
        seen.add(key)
        label(pos["name"])
        if kind=="buy":
            article = label(pos["sku"]).casefold()
            require(article not in sku,"Объедините повторный артикул в одну позицию")
            sku.add(article)
        if kind=="print":
            step = label(pos["step"])
            require(ho.safe(step) and step.lower().endswith(".step") and step.casefold() not in prints,
                    "Нужен уникальный соседний файл STEP печатной позиции")
            prints.add(step.casefold())
        parts = pos["parts"]
        require(isinstance(parts,list) and parts and all(isinstance(p,str) for p in parts)
                and (kind=="print" or len(parts)==1), "Объединять несколько вхождений можно только для печати")
        require(isinstance(pos["units"],list) and pos["units"],"Нужна хотя бы одна единица")
        for unit in pos["units"]:
            require(set(unit)==({"indices","orientation"} if kind=="print" else {"indices"}),
                    "Проверьте поля единицы")
            ids = unit["indices"]
            require(isinstance(ids,list) and ids and all(type(i) is int and 1<=i<=len(items) for i in ids),
                    "Неверный номер вхождения")
            require(len(set(ids))==len(ids) and assigned.isdisjoint(ids), "Вхождение учтено дважды")
            require(Counter(items[i-1]["part"] for i in ids)==Counter(parts),
                    "Типы деталей не совпадают с назначением вхождений")
            assigned.update(ids)
            if kind=="print":
                validate_pose(unit["orientation"])
    missing = sorted(set(range(1,len(items)+1))-assigned)
    require(not missing,"Не распределены вхождения "+str(missing))
    return items


def print_shape(pos, folder, tmp):
    path = folder/pos["step"]
    require(path.is_file() and not path.is_symlink() and path.resolve().parent==folder.resolve(),
            "Печатный STEP отсутствует или находится вне каталога карты")
    require(path.stat().st_size<=64*ho.MB, "Печатный STEP превышает 64 МиБ")
    raw = path.read_bytes()
    require(ho.digest(raw)==pos["sha256"], "Подмена печатного STEP "+pos["step"])
    snapshot = tmp/"unit.step"
    snapshot.write_bytes(raw)
    return ho.sd.read_step(snapshot)[0]


def check_print(bodies, pose, expected):
    combined = bodies[0]
    if len(bodies)>1:
        combined = combined.fuse(*bodies).clean()
    solids = combined.Solids()
    require(combined.isValid() and len(solids)==1,"Печатная единица не образует одно корректное тело")
    actual = ho.geo.placed(solids[0],pose)
    difference,_ = ho.sd.differences(expected,actual)
    require(difference["equal_within_tolerance"], "Печатный STEP не совпадает с формой или ориентацией")
    return difference["symmetric_mm3"]


def table(head, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream,delimiter=";")
    writer.writerow(head)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def outputs(report,parts_csv):
    positions,occ = report["positions"],report["occurrences"]
    def compact(value):
        return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    head = ["Поз.","Наименование","Получение","Шт.","Артикул","Вхождения по единицам","STEP для печати","SHA-256 STEP"]
    rows = [[p["id"],p["name"],LABEL[p["kind"]],p["qty"],p.get("sku",""),
             compact([u["indices"] for u in p["units"]]),p.get("step",""),p.get("sha256","")] for p in positions]
    links = table(["№","M3D","STEP","Поз.","Единица","Тело STEP сборки","Положение в сборке","Из сборки в печать",
                   "SHA-256 M3D","SHA-256 исходного STEP"],
                  ([x["index"],x["m3d"],x["step"],x["position"],x["unit"],x["body"],
                    compact(x["placement"]),compact(x["orientation"]) if x["orientation"] else "",
                    x["m3d_sha256"],x["step_sha256"]] for x in occ))
    buy = table(["Поз.","Артикул","Наименование","Шт."],
                ([p["id"],p["sku"],p["name"],p["qty"]] for p in positions if p["kind"]=="buy"))
    return {"parts.csv":parts_csv,"occurrences.csv":links,"units.csv":table(head,rows),"purchase.csv":buy,
            "report.json":(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode(),
            "index.html":page(report).encode()}


def page(report):
    def cell(value):
        return "<td>"+escape(str(value))+"</td>"
    def grid(columns,rows):
        return ("<div><table><thead><tr>"+"".join("<th>"+x+"</th>" for x in columns)+
                "</tr></thead><tbody>"+"".join("<tr>"+"".join(map(cell,row))+"</tr>" for row in rows)+
                "</tbody></table></div>")
    totals = report["counts"]
    positions = grid(["Поз.","Наименование","Получение","Шт.","Артикул / STEP","Вхождения по единицам"],
        ([p["id"],p["name"],LABEL[p["kind"]],p["qty"],p.get("sku",p.get("step","—")),
          " · ".join(" + ".join(map(str,u["indices"])) for u in p["units"])] for p in report["positions"]))
    links = grid(["№","Источник","Тело STEP","Поз.","Единица","Повороты и перенос в печать"],
        ([x["index"],x["m3d"],x["body"],x["position"],x["unit"],
          json.dumps(x["orientation"],ensure_ascii=False) if x["orientation"] else "—"]
         for x in report["occurrences"]))
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Контур · Состав сборки</title><style>
body{{font:16px/1.5 system-ui;color:#183346;background:#eff4f7;max-width:1080px;padding:20px;margin:auto}}
header,section{{background:white;border-radius:12px;padding:20px;margin:12px 0}}header{{border-top:5px solid #166977}}
h1,h2,p{{margin:6px 0}}strong{{color:#08634b}}div{{overflow:auto}}table{{border-collapse:collapse;width:100%}}
th,td{{text-align:left;padding:9px;border-bottom:1px solid #dfe7ed;white-space:nowrap}}th{{background:#ebf3f5}}
a{{color:#125d7b}}small{{overflow-wrap:anywhere}}</style>
<header>КОНТУР　/　СОСТАВ СБОРКИ<h1>{escape(report["assembly"])}</h1>
<p>Положение {escape(report["pose"])} · проверено по архиву и протоколу открытия</p>
<p>Вхождений {totals["occurrences"]} · типов деталей {totals["types"]} · позиций {totals["positions"]}</p>
<strong>Изготовить {totals["make"]}　·　Напечатать {totals["print"]}　·　Купить {totals["buy"]}</strong></header>
<section><h2>Комплект на одну сборку</h2>{positions}
<p>В закупку уже входят строки «Купить». Не прибавляйте их повторно. Номера со знаком + образуют одно печатное тело.</p>
<a href="units.csv">Комплект</a> · <a href="purchase.csv">Закупка</a></section>
<section><h2>Откуда взялись количества</h2>{links}
<p>Список исходных деталей описывает ту же сборку. Его количества не добавляются к комплекту.</p>
<a href="parts.csv">По типам деталей</a> · <a href="occurrences.csv">Вхождения</a> · <a href="report.json">Протокол</a>
<p><small>SHA-256 ZIP　{report["archive"]}</small></p></section></html>"""


def generate(spec,out,plan,plan_hash,audit,assembly,parts,shapes,parts_csv,version):
    require(audit["status"]==ho.PASS and audit["archive"]==plan["archive"],"Нет проверенной сборки")
    raw = spec.read_bytes()
    card = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=ho.unique)
    items = validate(card,plan,plan_hash)
    matches = audit["geometry"][card["pose"]]
    require(len(matches)==len(items) and all(x["status"]==ho.PASS for x in matches),
            "Не все вхождения подтверждены в STEP")
    counts = dict(types=len(parts),occurrences=len(items),positions=len(card["positions"]),make=0,print=0,buy=0)
    links = []
    with tempfile.TemporaryDirectory() as work:
        for pos in card["positions"]:
            kind = pos["kind"]
            pos["qty"] = len(pos["units"])
            counts[kind] += pos["qty"]
            if kind=="print":
                expected = print_shape(pos,spec.parent,Path(work))
            for ordinal,unit in enumerate(pos["units"],1):
                bodies = []
                for index in unit["indices"]:
                    item,match = items[index-1],matches[index-1]
                    source = item["part"]
                    require(match["index"]==index and match["part"]==source,"Потеряна связь с телом сборки")
                    m3d,step = source+".m3d",source+".step"
                    links.append(dict(index=index,position=pos["id"],unit=ordinal,body=match["body"],
                                      m3d=m3d,step=step,placement=item,orientation=unit.get("orientation"),
                                      m3d_sha256=plan["files"][m3d],step_sha256=plan["files"][step]))
                    if kind=="print":
                        bodies.append(ho.geo.placed(shapes[source],item))
                if kind=="print":
                    unit["difference_mm3"] = check_print(bodies,unit["orientation"],expected)
    report = dict(version=version,scope="assembly_composition",status=ho.PASS,
                  assembly=assembly,archive=audit["archive"],pose=card["pose"],
                  plan_sha256=plan_hash,composition_sha256=ho.digest(raw),counts=counts,
                  positions=card["positions"],occurrences=sorted(links,key=lambda x:x["index"]),
                  parts=parts,audit=audit,live_cad=False)
    files = outputs(report,parts_csv)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)/"complete"
        folder.mkdir()
        for name,content in files.items():
            (folder/name).write_bytes(content)
        if out.exists():
            raise FileExistsError(out)
        folder.rename(out)
    return dict(status=ho.PASS,counts=counts,report=str(out/"report.json"),live_cad=False)

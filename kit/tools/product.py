"""Neutral product map. Offline, no CAD session, no manufacturing approval."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import html
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from engineering import read_json
import numpy as np
from product_io import I, rigid, apply, pc, require, step, model3mf
from product_mesh import shells, compare, compare_step, box
from product_windows import project

VERSION = "1.0.0"
DEFAULTS = dict(bounds_mm=.01,volume_relative=.0001,surface_mm=.02)
SCOPE = "neutral_product_map"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources(folder):
    root = Path(folder).resolve(strict=True)
    require(root.is_dir(),"Укажите папку комплекта")
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".step",".stp",".stl",".3mf"):
            require(p.resolve().is_relative_to(root),"Ссылка за пределы комплекта")
            files[p.relative_to(root).as_posix()] = p
    require(len(set(k.casefold() for k in files))==len(files),"Совпадение путей без учёта регистра")
    return files


def text(value):
    return isinstance(value,str) and bool(value.strip())


def options(raw):
    spec = read_json(raw)
    require(type(spec) is dict and not set(spec)-{"source","stl_unit","limits","bindings","windows",
             "expected","purchase","required","files","job_plates"},"Ошибка полей карты комплекта")
    jobs=spec.get("job_plates",{})
    require(isinstance(jobs,dict) and all(text(k) and type(n) is int and n>0 for k,n in jobs.items()),
            "Для каждого архива укажите положительный номер нарезанного стола")
    require(text(spec.get("source")),"Укажите источник карты")
    require(spec.get("stl_unit") in (None,"mm","inch"),"Единицы STL должны быть mm или inch")
    limits = spec.get("limits",DEFAULTS.copy())
    require(set(limits)==set(DEFAULTS) and all(type(x) in (float,int) and np.isfinite(x) and x>0
                for x in limits.values()),"Ошибка порогов контроля")
    for field in ("bindings","windows","purchase","required","expected"):
        require(isinstance(spec.get(field,[]),list),"Нужен список "+field)
    require(all(text(k) for k in spec.get("expected",[])),"Неверный ID позиции")
    require(len(set(spec.get("expected",[])))==len(spec.get("expected",[])),"Повтор ожидаемой позиции")
    bindings = {}
    for binding in spec.get("bindings",[]):
        require(type(binding) is dict and not set(binding)-{"id","name","role","step","step_to_mesh",
                "stl","material","feature_source"} and text(binding.get("id")),"Неверная привязка")
        key = binding["id"]
        require(key not in bindings,"Повтор привязки "+key)
        require(binding.get("role","part") in ("part","gauge","graphic"),"Ошибка роли")
        require(all(text(binding[k]) for k in ("name","step","stl","material","feature_source") if k in binding),
                "Пустая ссылка или материал")
        require(binding.get("role")!="gauge" or not (set(binding)&{"step","step_to_mesh"}),
                "Калибр не может расходовать компонент STEP")
        if "step_to_mesh" in binding:
            rigid(binding["step_to_mesh"])
        bindings[key] = binding
    return spec,bindings,limits


def analyse(folder,raw):
    spec,bindings,limits = options(raw)
    paths = sources(folder)
    inventory = {k:sha(p.read_bytes()) for k,p in paths.items()}
    def load(name):
        data = paths[name].read_bytes()
        require(sha(data)==inventory[name],"Файл изменился в ходе чтения")
        return data
    steps = [k for k in paths if k.lower().endswith((".step",".stp"))]
    require(len(steps)==1,"Требуется один сборочный STEP")
    assembly = step(load(steps[0]))
    stls = [k for k in paths if k.lower().endswith(".stl")]
    plates = [k for k in paths if k.lower().endswith(".3mf")]
    require(plates and stls,"Нужны STL и 3MF")
    require(set(spec.get("job_plates",{}))<=set(plates),"Неизвестный файл в job_plates")
    problems = []
    def issue(kind,key,reason):
        problems.append(dict(kind=kind,id=key,reason=reason))
    if "files" in spec and spec["files"]!=inventory:
        issue("finding","files","Изменился состав или хеш файлов исходной карты")
    unit = spec.get("stl_unit")
    if not unit:
        issue("unverified","STL","Единицы STL не указаны. Сравнение с STL пропущено")
    windows = defaultdict(list)
    names = set()
    for window in spec.get("windows",[]):
        require(text(window.get("id")) and text(window.get("target")) and window["id"] not in names,
                "Нужны уникальный ID окна и ID сетки")
        names.add(window["id"])
        windows[window["target"]].append(window)

    occurrences = []
    for plate in plates:
        occurrences.extend(model3mf(load(plate),plate))
    counts = Counter(row["name"] for row,_ in occurrences)
    used, linked, roles, ids = set(),set(),defaultdict(set),set()
    probes,svg,cards = [],[],defaultdict(list)
    for row,tri in occurrences:
        key,name = row["id"],row["name"]
        ids.add(key)
        link = bindings.get(key,{})
        if "name" in link and link["name"]!=name:
            issue("finding",key,"Название объекта изменилось")
        role = link.get("role","unassigned")
        mat = link.get("material")
        if not mat:
            issue("unverified",key,"Материал печати не подтверждён")
        mesh_parts = shells(tri)
        row.update(role=role,material=mat,source=link.get("feature_source",spec["source"]),
                   faces_3mf=len(tri),shells=len(mesh_parts),bed_bounds=box(apply(rigid(row["mesh_to_bed"]),tri)).tolist())
        by_name = [k for k in stls if Path(k).stem==name]
        by_step = [k for k,(entry,_) in assembly.items() if name and name in (entry["name"],entry["instance"])]
        row.update(stl_candidates=by_name,step_candidates=by_step)
        ambiguous = not name or counts[name]>1
        stl = link.get("stl",by_name[0] if not ambiguous and len(by_name)==1 else None)
        component = link.get("step",by_step[0] if not ambiguous and len(by_step)==1 else None)
        if role=="gauge":
            component = None
        elif component not in assembly:
            issue("finding" if "step" in link else "unverified",key,"Нужно сопоставить экземпляр STEP")
            component = None
        elif component in used:
            issue("finding",key,"Повторное использование вхождения STEP "+component)
        else:
            used.add(component)
        if role=="unassigned" and component and unit and link:
            role = row["role"] = "part"
        roles[row["item"]].add(role)
        row.update(step=component,stl=stl,explicit=sorted(link))
        if component:
            row["step_name"] = assembly[component][0]["name"]
            row["step_to_mesh"] = rigid(link.get("step_to_mesh",I)).tolist()
        if stl not in stls:
            issue("finding" if "stl" in link else "unverified",key,"Нужно выбрать исходный STL")
        else:
            linked.add(stl)
            if unit:
                xyz,_,fmt = pc.parse(load(stl))
                if unit=="inch":
                    xyz *= 25.4
                parts = shells(xyz)
                row.update(faces_stl=len(xyz),stl_format=fmt,triangles_differ=len(tri)!=len(xyz),
                           stl_shells=len(parts),mesh_metrics=compare(xyz,tri,limits))
                if len(parts)!=len(mesh_parts) or row["mesh_metrics"]["exceeded"]:
                    issue("finding",key,"Различие оболочек или геометрии STL и 3MF")
                if component:
                    solids = assembly[component][1]
                    if len(solids)!=len(parts):
                        issue("finding",key,"Число тел STEP отличается от числа оболочек STL")
                    bodies = compare_step(solids,rigid(row["step_to_mesh"]),parts,limits)
                    row["bodies"] = bodies
                    for body in bodies:
                        if "metrics" not in body:
                            issue("unverified",key,"Неоднозначное соответствие тела и оболочки")
                        elif body["metrics"]["exceeded"]:
                            issue("finding",key,"STEP / STL, тело "+str(body["body"])+", превышение "+
                                  ", ".join(body["metrics"]["exceeded"]))
        for spec_window in windows.get(key,[]):
            if spec_window.get("frame")=="step" and not component:
                issue("unverified",key,"Пропущено окно без привязки STEP")
                continue
            results,views,card = project(spec_window,row,tri)
            probes.extend(results)
            svg.extend(views)
            if all(p["ok"] for p in results):
                cards[row["plate"]].append(card)
            else:
                issue("finding",key,"Проверьте положение окна "+card["id"])

    for key in sorted(set(assembly)-used):
        issue("unverified",key,"Нет подтверждённой пары для компонента STEP")
    for name in sorted(set(stls)-linked):
        issue("unverified",name,"Непривязанный STL")
    for key in sorted((set(spec.get("expected",[]))|set(bindings)|set(windows))-ids):
        issue("finding",key,"Потеряно ожидаемое вхождение")
    if "expected" in spec:
        for key in sorted(ids-set(spec["expected"])):
            issue("finding",key,"Дополнительное вхождение")
    for item,kinds in roles.items():
        if "unassigned" in kinds or ("gauge" in kinds and len(kinds)>1) or kinds=={"graphic"}:
            issue("unverified",item,"Неоднозначная роль позиции")

    def quantities(field):
        result = {}
        for record in spec.get(field,[]):
            require(set(record)=={"name","quantity","source"} and text(record["name"]) and
                    text(record["source"]) and type(record["quantity"]) is int and record["quantity"]>0
                    and record["name"] not in result, "Ошибка или повтор в "+field)
            result[record["name"]] = record["quantity"]
        return result
    purchase = quantities("purchase")
    required = quantities("required")
    for name,qty in required.items():
        if purchase.get(name,0)<qty:
            issue("unverified",name,"Согласовать закупку, по инструкции нужно "+str(qty))
    rows = [r for r,_ in occurrences]
    totals = dict(components=len(assembly),bodies=sum(len(solids) for _,solids in assembly.values()),
                  plates=len(plates),items=len(roles),meshes=len(rows),stls=len(stls),
                  mounted=sum(s in ({"part"},{"part","graphic"}) for s in roles.values()),
                  gauges=sum(s=={"gauge"} for s in roles.values()),
                  islands=sum(r["shells"] for r in rows if r["role"]=="graphic"),
                  matched_steps=len(used),matched_stls=len(linked),windows=len(probes),
                  purchase_positions=len(purchase),purchased=sum(purchase.values()))
    totals["unassigned"] = totals["items"]-totals["mounted"]-totals["gauges"]
    status = "finding" if any(p["kind"]=="finding" for p in problems) else "unverified" if problems else "pass"
    report = dict(version=VERSION,scope=SCOPE,status=status,source=spec["source"],map_sha256=sha(raw),
                  files=inventory,units="mm",stl_unit=unit,limits=limits,step_file=steps[0],
                  components=[m for m,_ in assembly.values()],occurrences=rows,windows=probes,
                  purchase=spec.get("purchase",[]),required=spec.get("required",[]),issues=problems,
                  counts=totals,physical_verified=False,native_verified=False,material_complete=all(r["material"] for r in rows))
    report["job_plates"]=spec.get("job_plates",{})
    basis=dict(files=inventory,options={k:v for k,v in spec.items() if k!="files"})
    report["basis_sha256"]=sha(json.dumps(basis,sort_keys=True,allow_nan=False,separators=(",",":")).encode())
    return report,svg,cards


def probe_cards(result,cards):
    """Regenerate the product side of a joint plan from measured data."""
    for plate,checks in cards.items():
        ids={c["id"] for c in checks}
        windows=[w for w in result["windows"] if w["id"] in ids]
        # Include the target and the actual transform even for symmetric geometry.
        basis=[{k:w[k] for k in ("id","target","feature","layer","z_mm","section_mm","frame_to_bed","bed_xy")}
               for w in windows]
        digest=sha(json.dumps(basis,sort_keys=True,allow_nan=False,separators=(",",":")).encode())
        link=dict(schema="kontur.probes/1",file=plate,geometry_sha256=result["files"][plate],
                  step_sha256=result["files"][result["step_file"]],basis_sha256=result["basis_sha256"],
                  probes_sha256=digest,job_plate=result["job_plates"].get(plate))
        yield dict(name=plate,part_to_bed=I.tolist(),checks=checks,product_link=link)


def save(result,folder,views,cards):
    def write(name,data):
        (folder/name).write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    folder.mkdir(parents=True,exist_ok=False)
    write("report.json",result)
    for i,card in enumerate(probe_cards(result,cards),1):
        write(f"probes-{i}.json",card)
    esc = lambda s: html.escape(str(s))
    page = ['<!doctype html><meta charset="utf-8"><title>Контур · Комплект изделия</title>',
            '<style>body{font:16px/1.5 system-ui;color:#162d41;margin:4%}table{border-collapse:collapse;width:100%}'
            'th,td{border-bottom:1px solid #d5dfe6;padding:.55em;text-align:left}th{background:#e8f4f4}'
            'figure{display:inline-block;margin:.6em;max-width:350px}li{margin:.4em}</style>',
            '<h1>Комплект изделия · '+esc(result["status"])+'</h1>',
            '<p>'+esc(result["source"])+' · мм · только нейтральные файлы. Проверка печати и открытия в CAD не выполнялась.</p>']
    fields = ["id","name","role","step","step_name","stl","shells","material","appearance","faces_stl","faces_3mf"]
    labels = ["Вхождение","Сетка","Роль","ID STEP","Имя STEP","STL","Оболочки","Материал","Свойство 3MF","Грани STL","Грани 3MF"]
    n = result["counts"]
    page.append(f'<p>Компоненты STEP — {n["components"]} · тела — {n["bodies"]} · столы — {n["plates"]} · '
                f'монтаж — {n["mounted"]} · калибры — {n["gauges"]} · без роли — {n["unassigned"]} · '
                f'острова графики — {n["islands"]}</p>')
    page.append("<p>STEP · "+esc(result["step_file"])+"</p><table><tr>"+"".join("<th>"+s+"</th>" for s in labels)+"</tr>")
    with (folder/"map.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer = csv.writer(stream,delimiter=";")
        writer.writerow(labels)
        for r in result["occurrences"]:
            values = [str(r.get(k) if r.get(k) is not None else "—") for k in fields]
            writer.writerow(["'"+s if s.lstrip().startswith(("=","+","-","@")) else s for s in values])
            page.append("<tr>"+"".join("<td>"+esc(x)+"</td>" for x in values)+"</tr>")
    page.append("</table><h2>Сверка формы, мм</h2><ul>")
    for r in result["occurrences"]:
        if r.get("triangles_differ"):
            page.append(f'<li>{esc(r["name"])} · разная триангуляция STL и 3MF · '
                        f'отклонение по отсчётам {r["mesh_metrics"]["surface_mm"]:.6f} мм</li>')
        for body in r.get("bodies",[]):
            met = body.get("metrics")
            if met and met["exceeded"]:
                page.append(f'<li>{esc(r["name"])} · тело {body["body"]} · габарит {met["bounds_mm"]:.6f} мм · '
                            f'объём {met["volume_delta_mm3"]:+.6f} мм³ ({100*met["volume_relative"]:.5f}%) · '
                            f'поверхность по отсчётам {met["surface_mm"]:.6f} мм</li>')
    page.append("</ul><h2>Закупка</h2><ul>")
    page.extend("<li>"+esc(p["name"])+" × "+str(p["quantity"])+" · "+esc(p["source"])+"</li>"
                for p in result["purchase"])
    page.append("</ul><h2>Замечания</h2><ul>")
    page.extend("<li>"+esc(p["id"])+" · "+esc(p["reason"])+"</li>" for p in result["issues"])
    page.append("</ul>")
    if views:
        page.append("<h2>Контрольные области</h2><p>Тёмный контур — сечение 3MF, зелёный — текущая область, оранжевый — прежняя.</p>")
    (folder/"report.html").write_text("\n".join(page+views),encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Сопоставить STEP, STL и геометрические 3MF")
    parser.add_argument("folder",type=Path)
    parser.add_argument("--map",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    try:
        args = parser.parse_args()
        require(not args.out.exists(),"Каталог результата уже существует")
        raw = args.map.read_bytes() if args.map else b'{"source":"inventory"}'
        report,views,cards = analyse(args.folder,raw)
        save(report,args.out,views,cards)
        code = ("pass","finding","unverified").index(report["status"])
        summary = dict(counts=report["counts"],issues=len(report["issues"]),report=str(args.out/"report.json"))
    except (Exception,SystemExit) as exc:
        if isinstance(exc,SystemExit) and exc.code==0:
            return 0
        code,summary = 3,dict(reason=str(exc) or type(exc).__name__)
    status = ("pass","finding","unverified","error")[code]
    print(json.dumps(dict(summary,scope=SCOPE,status=status,decision=status,code=code,version=VERSION),
                     ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())

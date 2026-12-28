"""Контур · ведомость плоской сборки и проверяемый комплект для корпуса 07."""
import argparse
from collections import Counter
import csv
import hashlib
from html import escape
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

import ezdxf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import handoff as ho
import proof_json as proof_doc
from stepdiff import bounds, read_shape, cq, require

VERSION = "0.3.1"
COMPOSITION_VERSION = "0.3.0"  # Unchanged composition calculation and report schema.
E = HERE.parent / "evidence"
PDF_PY = Path(sys.executable)
KEYS = ("case07-nominal", "case07-large", "hinge08-nominal")
LARGE = KEYS[1]
LABELS = dict(body="Основание", lid="Крышка", pin="Ось", leaf="Пластина", stop="Упор")
STAMP = {"1":"Kontur93", "2":"КТ.07.02 СБ", "5":"—", "6":"1:1", "9":"КБ Контур"}
DRAWING = ("case.cdw", "case.dxf", "case.pdf")
REQUIRED = {"body.m3d","body.step","lid.m3d","lid.step","case.a3d","case.step",*DRAWING,
            "manifest.json","capture.json","index.html","parts.csv"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)+"\n").encode()


def capture(folder):
    """Keep provenance and measurements, omit local paths, GUIDs and raw replies."""
    def read(key):
        return ho.load(folder/(key+".json"))

    records = {}
    for key in KEYS:
        reply = read(key)
        bom = reply["bom"]
        spec = reply["specification"]
        require(spec["count"] == 0 and not spec["rows"] and
                any(s.startswith("specification_absent") for s in spec["notes"]), "Изменился статус спецификации")
        for r in bom["rows"]:
            path = Path(r["file"])
            require(path.parent.name == key, "Источник состава вне редакции")
            r["file"] = path.name
        records[key] = {k:bom[k] for k in ("rows","instances","unique_files","instances_walked","skipped","group_by")}
        records[key]["specification"] = "absent"

    snapshots = {}
    for name in ("views","before","after","final"):
        views = read(name)["views"]
        require([v["number"] for v in views] == [0,1,2,3] and views[0]["view_type"]=="vt_System", "Набор видов")
        rows = []
        for v in views[1:]:
            model = Path(v["source_path"])
            require(model.name=="case.a3d" and model.parent.name==(KEYS[0] if name=="views" else LARGE),
                    "Чужая ссылка вида")
            rows.append({k:v[k] for k in ("number","scale","projection_link","contour_min","contour_max",
                                         "gabarit_min","gabarit_max")})
        snapshots[name] = rows
    dims = []
    for n in (1,3):
        for d in read("dims-"+str(n))["dimensions"]:
            dims.append(dict(view=n, **{k:d[k] for k in ("point1","point2","kind","value_mm","nominal_mm",
                                                      "caption","caption_overridden","valid")}))
    trace = read("trace")
    require(all(t["status"]=="succeeded" for t in trace), "Есть ошибки MCP")
    cells = {c["cell_id"]: c["read_back"] for c in read("cells")["cells"] if c["exists"]}
    overlap = read("overlap")
    return dict(boms=records, snapshots=snapshots, dimensions=dims, stamp=cells, pdf=read("pdf"),
                export=read("export"), proof=read("proof"), rebuild=read("rebuild")["rebuild_returned"],
                overlap=overlap["overlaps"], texts=overlap["texts_checked"], calls=Counter(t["op"] for t in trace))


def quantities(bom, expected):
    """A missing specification never implies zero physical components."""
    require(bom["group_by"]=="file" and not any(bom["skipped"].values()), "Неполный обход")
    counts = {}
    for row in bom["rows"]:
        n, qty = row["file"], row["instances"]
        require(n not in counts and type(qty) is int and qty>0, "Дубликат или неверное количество")
        counts[n] = qty
    require(counts == expected and sum(counts.values())==bom["instances"]==bom["instances_walked"]
            and len(counts)==bom["unique_files"], "Расхождение состава и плана")
    return counts


def size(shape):
    box = bounds(shape)
    return [round(box[i+3]-box[i], 4) for i in range(3)]


def inventory(source, plan, probe, bom, work):
    """Compare native instance counts, independent placement plan, STEP and earlier live probe."""
    audit = ho.Audit(plan)
    counts = quantities(bom, audit.bom)
    require(audit.run(source,probe)["status"]==ho.PASS, "Проверка передачи сборки не пройдена")
    require(bom["specification"]=="absent", "Требуется разбор собственной спецификации")
    solids, files, parts = {}, {}, []
    with zipfile.ZipFile(source) as archive:
        for name, sha in plan["files"].items():
            data = archive.read(name)
            require(digest(data)==sha, "Изменён исходный файл")
            if name.endswith((".step",".a3d",".m3d")):
                files[name] = data
            if name.endswith(".step") and (name not in plan["assemblies"] or name=="case.step"):
                path = work/name
                path.write_bytes(data)
                solids[path.stem] = read_shape(path)[0]
    for i, (name, count) in enumerate(sorted(counts.items()),1):
        stem = Path(name).stem
        parts.append(dict(position=i, file=name, name=LABELS.get(stem,stem), qty=count,
                          xyz=size(solids[stem]), sha256=plan["files"][name]))
    info = dict(archive=plan["archive"], parts=parts, count=sum(counts.values()),
                specification=bom["specification"], handoff=ho.PASS)
    if "case" in solids:
        info["xyz"] = size(solids["case"])
    return info, solids, files


def example(key, bom, work):
    return inventory(E/"export094"/(key+".zip"), ho.load(E/"transfer01/plans"/(key+".json")),
                     ho.load(E/"transfer01/probes"/(key+".json")), bom, work)


def check_views(log, small, large):
    require(log["rebuild"] is True and small!=large, "Нет подтверждения изменения")
    for stage, rows in log["snapshots"].items():
        x,y,z = small if stage in ("views","before") else large
        require([v["number"] for v in rows]==[1,2,3] and
                proof_doc.same_document([v["projection_link"] for v in rows],[False,True,True]), "Связь проекций")
        for v, wh in zip(rows, ([x,y],[x,z],[z,y])):
            w = [round(b-a,4) for a,b in zip(v["contour_min"],v["contour_max"])]
            require(w==wh and v["scale"]==1, "Контур вида "+stage)
            lo,hi = v["gabarit_min"],v["gabarit_max"]
            require(20<=lo[0]<hi[0]<=415 and 60<=lo[1]<hi[1]<=278, "Выход за рабочую рамку")
    require(set(log["snapshots"])=={"views","before","after","final"}, "Не хватает замера")
    require(log["stamp"]==STAMP and log["texts"]==4 and log["overlap"]==[], "Надписи")
    x,y,z = large
    anchors = [(1,[0,y],[x,y],x),(1,[0,0],[0,y],y),(3,[0,y],[z,y],z)]
    require(len(log["dimensions"])==3, "Число размеров")
    for d, (v,a,b,value) in zip(log["dimensions"], anchors):
        require(d["view"]==v and d["kind"]=="linear" and d["valid"] is True and d["caption_overridden"] is False
                and d["point1"]==a and d["point2"]==b and d["caption"]==f"{value:g}"
                and d["value_mm"]==d["nominal_mm"]==value, "Размер или его привязка")

def check_dxf(file, xyz, views, lid):
    doc = ezdxf.readfile(file)
    model = doc.modelspace()
    dims = model.query("DIMENSION")
    require(doc.units==4 and sorted(d.get_measurement() for d in dims)==sorted(xyz)
            and all(d.dxf.text in ("","<>") for d in dims), "Размеры DXF")
    texts = [e.plain_text() for insert in model.query("INSERT") for e in insert.virtual_entities()
             if e.dxftype() in ("TEXT","MTEXT")]
    require(set(STAMP.values())<=set(texts), "Штамп DXF")
    lines = model.query("LINE")
    def edge(a,b):
        return tuple(sorted((a,b)))

    expected = Counter()
    def rectangle(x,y,X,Y):
        loop = [(x,y),(X,y),(X,Y),(x,Y),(x,y)]
        expected.update(edge(a,b) for a,b in zip(loop,loop[1:]))

    for i, v in enumerate(views):
        x,y = v["contour_min"]
        X,Y = v["contour_max"]
        if i==0:
            rectangle(x,y,X,Y)
        elif i==1:
            rectangle(x,y,X,y+lid)
            rectangle(x,y+lid,X,Y)
        else:
            rectangle(x,y,X-lid,Y)
            rectangle(X-lid,y,X,Y)
    observed = Counter(edge((e.dxf.start.x,e.dxf.start.y),(e.dxf.end.x,e.dxf.end.y)) for e in lines)
    require(observed==expected and len(model)==len(lines)+len(dims)+1, "Проекции DXF")
    return dict(lines=len(lines), size_mm=[d.get_measurement() for d in dims], stamp=True)


def check_pdf(path, python, xyz):
    try:
        proc = subprocess.run([str(python),"-I","-B",str(HERE/"sheet_pdf_check.py"),str(path)],
                              capture_output=True,timeout=60)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise MissingEvidence("Не удалось запустить проверку PDF. Проверьте --pdf-python") from exc
    if proc.returncode and (b"ModuleNotFoundError" in proc.stderr or not (HERE/"sheet_pdf_check.py").is_file()):
        raise MissingEvidence("Для проверки PDF нужны sheet_pdf_check.py и Python с pypdf")
    require(proc.returncode==0,"Не удалось прочитать лист PDF")
    data = json.loads(proc.stdout)
    glyphs = data.pop("glyphs")
    require(glyphs.startswith("".join(f"{n:g}" for n in xyz)+"Масса")
            and all(t in glyphs for t in STAMP.values()) and "ФорматA3" in glyphs, "Текст PDF")
    return dict(**data, stamp=True, sizes=True, unicode_map="unreliable")


def check_sources(log, files):
    proof = log["proof"]
    require(isinstance(proof,dict) and proof.get("mcp") in ("0.24.0","0.25.0") and proof.get("cad")=="24.0.0.0"
            and type(proof.get("rescued")) is int and proof["rescued"]==0
            and all(proof.get(k) is True for k in ("launched","owned","released","exited")),
            "Не подтверждены запуск, владение и завершение сеанса")
    pdf, export = log["pdf"],log["export"]
    require(isinstance(pdf,dict) and isinstance(export,dict)
            and type(pdf.get("code")) is int and pdf["code"]==1
            and type(pdf.get("localViews")) is int and pdf["localViews"]==3
            and pdf.get("unchanged") is True and export.get("unchanged") is True,
            "Нет подтверждения переноса")
    require(pdf["files"]=={k:digest(files[k]) for k in ("case.pdf","case.cdw","case.a3d","body.m3d","lid.m3d")}
            and all(digest(files["case."+s])==export[s] for s in ("cdw","dxf")), "Подмена редакции")


def csv_parts(rows, assembly):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["Сборка","Поз.","Наименование","Файл","Шт.","X, мм","Y, мм","Z, мм","SHA-256 M3D"])
    for r in rows:
        writer.writerow([assembly,r["position"],r["name"],r["file"],r["qty"],
                         *(f"{v:g}".replace(".",",") for v in r["xyz"]),r["sha256"]])
    return buf.getvalue().encode("utf-8-sig")


def figure(shape, direction):
    svg = cq.exporters.getSVG(shape, dict(width=230,height=None,marginLeft=8,marginTop=8,
        showAxes=False,showHidden=False,projectionDir=direction,strokeColor=(22,73,87)))
    attrs = ET.fromstring(svg).attrib
    viewbox = 'viewBox="0 0 {} {}"'.format(attrs["width"],attrs["height"])
    return svg[svg.index("<svg"):].replace("<svg", "<svg "+viewbox, 1)


def html(info, solids, visible):
    def mm(values):
        return " × ".join(f"{n:g}" for n in values)
    rows = ""
    for p in info["parts"]:
        stem = Path(p["file"]).stem
        svg = figure(solids[stem], (1,-1,-1))
        rows += f"""<tr><td>0{p['position']}</td><td>{svg}</td>
        <td><strong>{escape(p['name'])}</strong><br><span>{p['file']}</span></td>
        <td>{mm(p['xyz'])}</td><td>{p['qty']}</td></tr>"""
    inset = info["parts"][1]["xyz"][2]-visible
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{STAMP['2']} · Корпус с крышкой</title>
<style>
*{{box-sizing:border-box}}body{{margin:5% auto;padding:0 4%;max-width:1060px;font:16px/1.5 'Segoe UI',sans-serif;color:#142f40}}
header,footer{{display:flex;justify-content:space-between;border-top:2px solid #164957;padding-top:12px;gap:12px;flex-wrap:wrap}}
header,th,span,footer{{font-size:14px;color:#3d6370}}h1{{line-height:1.15;font-size:clamp(28px,5vw,46px);margin:28px 0 8px;letter-spacing:-.03em}}
p{{margin:10px 0 22px}}a{{color:#006e66;margin-right:16px}}table{{border-collapse:collapse;white-space:nowrap;width:100%}}
th,td{{border-bottom:1px solid #b4cbd0;text-align:left;padding:10px}}th{{background:#eef5f5}}td:last-child{{text-align:center}}
svg{{width:175px;height:auto;display:block}}section{{overflow:auto}}aside{{padding:16px 20px;margin:22px 0;background:#eff6f6;border-left:4px solid #007970}}
@media print{{body{{padding:0;font-size:14px}}svg{{width:125px}}nav{{display:none}}th,td{{padding:6px}}section{{overflow:visible}}}}
</style>
<header><b>КОНТУР &nbsp; / &nbsp; ВЕДОМОСТЬ СОСТАВА</b><b>{STAMP['2']} &nbsp; · &nbsp; LARGE</b></header>
<h1>Корпус с крышкой</h1>
<p>Габарит сборки <b>{mm(info['xyz'])} мм</b> &nbsp; · &nbsp; 2 позиции &nbsp; · &nbsp; {info['count']} шт.</p>
<section><table><thead><tr><th>Поз.</th><th>Вид изнутри</th><th>Деталь</th><th>X × Y × Z, мм</th><th>Шт.</th></tr></thead>
<tbody>{rows}</tbody></table></section>
<aside><b>Высота в сборе</b><br>Крышка добавляет {visible:g} мм к высоте основания. Ещё {inset:g} мм входят внутрь корпуса.
Размеры в таблице учитывают весь объём каждой детали в её локальных осях.</aside>
<p>Количество взято из сборки КОМПАС, размеры и виды деталей получены из STEP. В модели Kontur93 нет собственной спецификации.
Названия и номера позиций присвоены в ведомости. Материал и масса требуют подтверждения.</p>
<footer><nav><a href="case.pdf">Чертёж A3</a><a href="parts.csv">Таблица CSV</a></nav>
Контрольный комплект &nbsp; / &nbsp; Без допуска в производство</footer></html>""".encode()


def generate(log, drawing, python):
    result, files = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for key in KEYS:
            info, shapes, original = example(key, log["boms"][key], work)
            result[key] = info
            if key==LARGE:
                files, solids = original, shapes
        files.update(drawing)
        check_sources(log, files)
        main = result[LARGE]
        xyz = main["xyz"]
        visible = xyz[2]-main["parts"][0]["xyz"][2]
        check_views(log, result[KEYS[0]]["xyz"], xyz)
        for name in DRAWING:
            (work/name).write_bytes(files[name])
        dxf = check_dxf(work/"case.dxf", xyz, log["snapshots"]["final"], visible)
        pdf = check_pdf(work/"case.pdf", python, xyz)
        files["parts.csv"] = csv_parts(main["parts"], STAMP["2"])
        files["index.html"] = html(main, solids, visible)
        files["capture.json"] = encode(log)
        report = dict(version="0.1.0",cadquery=cq.__version__,ezdxf=ezdxf.__version__,python=sys.version.split()[0],
                      cases=result,revision=LARGE,designation=STAMP["2"],dxf=dxf,pdf=pdf,
                      files={k:digest(v) for k,v in files.items()})
        files["manifest.json"] = encode(report)
        return files


def pack(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name),data,compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def unpack(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(len(z.infolist())==len(REQUIRED) and set(z.namelist())==REQUIRED
                and sum(e.file_size for e in z.infolist())<64*1024**2, "Состав ZIP")
        files = {n:z.read(n) for n in z.namelist()}
        manifest = json.loads(files["manifest.json"],object_pairs_hook=ho.unique)
        require(manifest["files"]=={k:digest(v) for k,v in files.items() if k!="manifest.json"},
                "Изменён файл в ZIP")
        return files


def verify_archive(raw, python, trusted=proof_doc.OMITTED):
    """Check the delivered revision from its own files. Never consult the test repository."""
    files = unpack(raw)
    manifest = json.loads(files["manifest.json"],object_pairs_hook=ho.unique)
    if trusted is not proof_doc.OMITTED:
        require(proof_doc.same_document(manifest,trusted),"Отличие от внешнего манифеста")
    require(manifest["revision"]==LARGE and manifest["designation"]==STAMP["2"],"Редакция или обозначение")
    log = json.loads(files["capture.json"],object_pairs_hook=ho.unique)
    if not log.get("proof") or not log.get("pdf") or not log.get("export"):
        raise MissingEvidence("Нет протокола сеанса CAD или экспорта")
    check_sources(log,files)
    main = manifest["cases"][LARGE]
    bom = log["boms"][LARGE]
    counts = quantities(bom,{"body.m3d":1,"lid.m3d":1})
    require(main["count"]==sum(counts.values()) and main["handoff"]==ho.PASS and
            main["specification"]==bom["specification"]=="absent","Состав архивной редакции")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # Only fixed names from the allowlist. No archive paths or CAD executables are opened.
        for name in ("body.step","lid.step","case.step","case.dxf","case.pdf"):
            (work/name).write_bytes(files[name])
        parts = []
        shapes = {}
        for pos,stem in enumerate(("body","lid"),1):
            shape,_ = ho.sd.read_step(work/(stem+".step"))
            shapes[stem] = shape
            name = stem+".m3d"
            parts.append(dict(position=pos,file=name,name=LABELS[stem],qty=counts[name],
                              xyz=size(shape),sha256=digest(files[name])))
        require(parts==main["parts"],"Детали, размеры или SHA-256 M3D")
        assembly,_ = read_shape(work/"case.step")
        xyz = size(assembly)
        require(xyz==main["xyz"],"Габарит сборки")
        # Case 07 places the base upside down and the lid on its upper rim.
        bodies,_ = ho.solids(work/"case.step")
        require(len(bodies)==2,"Число тел сборки")
        x,y,h = parts[0]["xyz"]
        expected = [shapes["body"].rotate((0,0,0),(1,0,0),180).translate((0,y,h)),
                    shapes["lid"].translate((0,0,h))]
        for part in expected:
            matches = [i for i,b in enumerate(bodies) if ho.geo.near(bounds(part),bounds(b),.001)
                       and ho.sd.differences(part,b)[0]["equal_within_tolerance"]]
            require(len(matches)==1,"Форма или размещение STEP сборки")
            bodies.pop(matches[0])
        visible = xyz[2]-h
        require(files["parts.csv"]==csv_parts(parts,STAMP["2"]),"Ведомость CSV")
        require(files["index.html"]==html(main,shapes,visible),"Ведомость HTML")
        check_views(log,manifest["cases"][KEYS[0]]["xyz"],xyz)
        dxf = check_dxf(work/"case.dxf",xyz,log["snapshots"]["final"],visible)
        require(dxf==manifest["dxf"],"Расхождение отчёта DXF")
        pdf = check_pdf(work/"case.pdf",python,xyz)
        require(all(manifest["pdf"][k]==v for k,v in pdf.items() if k!="pypdf"),"Расхождение отчёта PDF")
    return files,log


class MissingEvidence(Exception):
    pass


def archive_csv(args):
    """Derive a parts list only from a successfully verified delivery."""
    spec = getattr(args, "composition", None)
    if not args.plan or not args.out or args.out.exists():
        raise ValueError("Укажите --plan и новый путь --out")
    raw_plan = args.plan.read_bytes()
    plan = json.loads(raw_plan.decode("utf-8-sig"), object_pairs_hook=ho.unique)
    probe = ho.load(args.probe) if args.probe else None
    result = ho.Audit(plan).run(args.archive, probe)
    if result["status"] != ho.PASS:
        return dict(status=result["status"], package=result["package_status"],
                    native=result["native_status"], report=None,
                    issues=[r["code"] for r in result["checks"] if r["status"]!=ho.PASS][:12])
    assembly, = (n for n in plan["files"] if n.endswith(".a3d"))
    rows = []
    raw = args.archive.read_bytes()
    require(digest(raw)==result["archive"], "ZIP изменён после проверки")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(raw)) as z:
        shapes = {}
        for i, (name, qty) in enumerate(sorted(result["bom"].items()), 1):
            for label in (assembly,name):
                require(label.strip() and label.lstrip()[0] not in "=+-@", "Недопустимое имя для CSV")
            step = name[:-4]+".step"
            payload = z.read(step)
            require(digest(payload)==plan["files"][step], "Изменён STEP")
            file = Path(tmp)/"part.step"
            file.write_bytes(payload)
            shape = ho.sd.read_step(file)[0]
            shapes[name[:-4]] = shape
            rows.append(dict(position=i,file=name,name=name[:-4],qty=qty,
                             xyz=size(shape),sha256=plan["files"][name]))
        if spec:
            import sheet_composition as composition
            return composition.generate(spec,args.out,plan,digest(raw_plan),result,assembly,
                                        rows,shapes,csv_parts(rows,assembly),COMPOSITION_VERSION)
    with args.out.open("xb") as out:
        out.write(csv_parts(rows, assembly))
    return dict(status="pass",parts=len(rows),instances=sum(result["bom"].values()),
                report=str(args.out))


def execute(args):
    if args.archive:
        if args.replay or args.manifest:
            raise ValueError("Для --archive нужны --plan и --probe")
        return archive_csv(args)
    if args.plan or args.probe or getattr(args, "composition", None):
        raise ValueError("Для --plan, --probe и --composition нужен --archive")
    if args.manifest and not args.verify:
        raise ValueError("--manifest применяется с --verify")
    if args.replay and not args.verify:
        raise ValueError("--replay применяется с --verify")
    if args.bom:
        if not args.out or args.out.exists():
            raise ValueError("Укажите новый CSV в --out")
        bom = ho.load(args.capture)["boms"][args.bom]
        with tempfile.TemporaryDirectory() as tmp:
            info, _, _ = example(args.bom, bom, Path(tmp))
        with args.out.open("xb") as stream:
            stream.write(csv_parts(info["parts"], args.bom))
        return dict(status="pass",parts=len(info["parts"]),instances=info["count"],report=str(args.out))
    if args.verify:
        raw = args.verify.read_bytes()
        trusted = proof_doc.load_object(args.manifest) if args.manifest is not None else proof_doc.OMITTED
        files,log = verify_archive(raw,args.pdf_python,trusted)
        if args.replay:
            try:
                rebuilt = generate(log,{k:files[k] for k in DRAWING},args.pdf_python)
            except FileNotFoundError as exc:
                raise MissingEvidence("Архив проверен. Для повторения отсутствует "+Path(exc.filename).name) from exc
            require(files==rebuilt,"Расхождение при повторной сборке")
    else:
        if not args.out or args.out.exists():
            raise ValueError("Укажите новую папку --out")
        src = args.live_dir
        files = generate(capture(src), {n:(src/n).read_bytes() for n in DRAWING}, args.pdf_python)
        raw = pack(files)
        require(unpack(raw)==files, "Чтение ZIP")
        args.out.mkdir(parents=True)
        for name in ("index.html","parts.csv","case.pdf","manifest.json","capture.json"):
            (args.out/name).write_bytes(files[name])
        (args.out/"case07-large.zip").write_bytes(raw)
    return dict(status="pass",files=len(files),sha256=digest(raw),native="recorded",live_cad=False,
                trust="external_manifest" if args.manifest else "internal_consistency",replay=args.replay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-python",type=Path,default=PDF_PY)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--archive",type=Path,help="Плоская сборка ZIP → ведомость CSV")
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--probe",type=Path)
    parser.add_argument("--composition",type=Path,help="Карта изготовления и закупки для --archive. В --out укажите новый каталог")
    mode.add_argument("--live-dir",type=Path)
    mode.add_argument("--verify",type=Path)
    mode.add_argument("--bom",choices=KEYS)
    parser.add_argument("--manifest",type=Path,help="Отдельный доверенный манифест для --verify")
    parser.add_argument("--replay",action="store_true",help="Дополнительно повторить стендовый опыт")
    parser.add_argument("--capture",type=Path,default=E/"sheet01/capture.json")
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    scope = ("assembly_composition" if args.composition else "parts_list" if args.bom or args.archive
             else "drawing_replay" if args.replay else "drawing_package")
    try:
        summary = execute(args)
        code = ho.CODES[summary["status"]]
    except MissingEvidence as exc:
        code,summary = 2,dict(status="unverified",reason=str(exc))
    except (ho.sd.Unverified,zipfile.BadZipFile,KeyError,json.JSONDecodeError) as exc:
        code,summary = 1,dict(status="rejected",reason=str(exc))
    except Exception as exc:
        code,summary = 3,dict(status="error",reason=str(exc))
    summary.update(scope=scope,code=code,version=VERSION,decision=("pass","finding","unverified","error")[code])
    print(json.dumps(summary,ensure_ascii=False))
    return code


if __name__=="__main__":
    sys.exit(main())

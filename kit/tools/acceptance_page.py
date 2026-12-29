"""Static local report. All links point into the freshly computed result."""
from html import escape
from pathlib import Path


def esc(value):
    return escape(str(value),quote=True)


def num(value):
    return f'{value:.6f}'.rstrip('0').rstrip('.').replace('.',',')


def describe(r):
    s=r.get('now',{})
    parts=[]
    if s.get('value') is not None:
        if 'samples' in s:
            parts.append('Позиций '+str(s['samples']))
            if s.get('first_q') is not None:
                parts.append('Первое нарушение при '+num(s['first_q'])+r['motion_unit'])
            if 'conflict' in s:
                hit=s['conflict']
                reason={'missing_contact':'Нет обязательного контакта','low':'Малый зазор','overlap':'Пересечение','touch':'Касание'}
                parts.append(reason.get(hit['kind'],'Конфликт')+' · '+' / '.join(hit['pair']))
                parts.append('Зазор пары '+num(hit['gap_mm'])+' мм')
            if s.get('intersection'):
                parts.append('Пересечение до '+num(s['intersection'])+' мм³')
            elif 'conflict' not in s:
                parts.append('Мин. зазор '+num(s['value'])+' мм')
        elif r.get('kind')=='bore_lock' and s.get('observed'):
            old,new=s['target'],s['observed']
            parts.append('Ø'+num(old['diameter'])+' × '+num(old['length'])+' → Ø'+num(new['diameter'])+' × '+num(new['length'])+' мм')
            parts.append('Сдвиг торцов '+num(s['deviation']['ends'])+' мм')
        elif r.get('kind')=='plane_lock' and s.get('observed'):
            data=s['observed']
            parts.append('Макс. отклонение '+num(s['value'])+' мм · точка '+
                         str(data['worst_index']+1)+' из '+str(len(data['points'])))
        elif r.get('kind') in ('gap','no_overlap') and s.get('intersection'):
            parts.append('Пересечение '+num(s['intersection'])+' мм³')
        else:
            prefix='Отклонение ' if r.get('kind','').endswith('_lock') else ''
            parts.append(prefix+num(s['value'])+' '+s.get('unit',''))
    if 'tol' in s:
        parts.append('Допуск '+num(s['tol'])+' '+s.get('unit',''))
    if 'coverage' in s:
        c=s['coverage']
        parts.append(f"В движении {c['included']} из {c['total']} позиций · измерений {c['measurements']}")
    if s.get('unresolved'):
        parts.append('Не проверено интервалов '+str(s['unresolved']))
    if r['detail']:
        parts.append(r['detail'])
    return ' · '.join(parts)


def render(d):
    states={'pass':'Выполнено','fail':'Нарушено','error':'Ошибка','unverified':'Нет данных'}
    changes={'fixed':'Исправлено','new':'Новое нарушение','lost':'Нет данных','persistent':'Сохранилось'}
    order=['error','fail','unverified','pass']
    sections=[]
    for row in sorted(d['checks'],key=lambda x:(x['level']=='wish',order.index(x['status']),x.get('change')!='fixed')):
        state=row['status']
        tag=changes.get(row.get('change'),states[state])
        if row['level']=='wish':
            tag='Пожелание · '+tag
        link=''
        if row.get('href'):
            label='Открыть в 3D' if 'now' in row else 'Подробности'
            link=f'<a href="{esc(row["href"])}">{label} ↗</a>'
        basis={'sampled':'по выборке','model':'по модели','manual':'ручная проверка','files':'по файлам'}[row['basis']]
        key='wish' if row['level']=='wish' else state
        sections.append(f'<article data-filter="{key}" class="{state}"><strong>{tag}</strong>'
                        f'<div><small>{esc(row["section"])}　{esc(row.get("id",""))}　·　{basis}</small>'
                        f'<h3>{esc(row["label"])}</h3><p>{esc(describe(row))}</p></div>{link}</article>')
    code=d['code']
    gate=['Выполнено по плану','Нужна правка','Приёмка не завершена','Ошибка проверки'][code]
    buttons='<button data-key="all" aria-pressed="true">Все</button>'
    for s in ('fail','unverified','error','pass','wish'):
        count=sum(d['wish'].values()) if s=='wish' else d['required'][s]
        title='Пожелания' if s=='wish' else states[s]
        buttons+=f'<button data-key="{s}" aria-pressed="false">{title} · {count}</button>'
    hashes=''.join(f'<p>{esc(k)} · {esc(v["name"])}<br><code>{v["sha256"]}</code></p>' for k,v in d['inputs'].items())
    notes=' · '.join(d['coverage'])
    return (Path(__file__).with_name('acceptance.html').read_text('utf8')+
            f'<header><b>КОНТУР　{d["version"]}</b><span>Приёмка изделия　/　код {code}</span></header>'
            f'<main><h1>{esc(d["title"])}</h1><h2 class="{["pass","fail","unverified","error"][code]}">{gate}</h2>'
            f'<p>Выполнено обязательных пунктов {d["required"]["pass"]} из {sum(d["required"].values())}. '
            'Пожелания показаны отдельно.</p>'
            f'<p>{esc(notes)}</p><nav>{buttons}</nav><section>'+''.join(sections)+'</section>'
            '<p id="empty" hidden>По этому фильтру пунктов нет.</p>'
            '<footer>Проверены условия плана. Движение и поверхности оцениваются по выборке. '
            'Физические испытания не проводились. <a href="report.json">Данные JSON</a></footer>'
            f'<details><summary>Входные файлы и SHA-256</summary>{hashes}</details></main></body></html>')

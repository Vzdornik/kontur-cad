"""Предложить проверки по эталонной сборке STEP. Выбор конструктора обязателен."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import features
import requirements as rq
import viewer
import proof_json
from stepdiff import Unverified, require


def encode(value):
    return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()


def approve(model,draft,selection):
    require(set(selection)=={'reference_sha256','choices'} and
            selection['reference_sha256']==draft['reference_sha256']==model.sha,
            'Выбор относится к другому эталону или не указан SHA-256')
    choices=selection['choices']
    require(isinstance(choices,list) and choices,'Выберите обязательные требования')
    options={x['rule']['id']:x['rule'] for x in draft['proposals']}
    rules=[]
    for c in choices:
        require(isinstance(c,dict) and isinstance(c.get('id'),str) and c['id'] in options,'Нет такого предложения')
        r=options[c['id']].copy()
        fields={'id','level'}
        if r['kind'] in features.FIELDS:
            fields.add('tol')
        if r['kind']=='datum_lock' and 'base' in c:
            fields.add('base')
        require(set(c)==fields,'Проверьте уровень, базу и допуск '+r['id'])
        rules.append(dict(r,**c))
    card=dict(schema='kontur.requirements/1',reference_sha256=model.sha,title=draft['title'],requirements=rules)
    rq.validate(card)
    for rule in rules:
        result=rq.check(rule,model,model)
        require(result['status']=='pass',rule['id']+' · '+result.get('reason','Не прошёл самопроверку'))
    return card


def execute(args):
    require(not args.out.exists(),'Нужен новый каталог')
    title=args.title or args.step.stem
    require(rq.valid_string(title),'Проверьте заголовок')
    model=rq.Model(args.step,args.step.read_bytes())
    draft=features.suggest(model,title)
    card=approve(model,draft,proof_json.load_object(args.selection)) if args.selection else None
    meta=dict(title=title,subtitle='Предложения из STEP · мм',sha256=model.sha)
    data=viewer.scene(args.step,model.sha,model.rows,meta,None)
    data['capture']=draft
    if card:
        data['selected']=card['requirements']
    viewer.write_view(data,args.out,0,'capture')
    (args.out/'draft.json').write_bytes(encode(draft))
    summary=dict(page=str(args.out/'index.html'),reference_sha256=model.sha,
                 proposals=len(draft['proposals']),skipped=len(draft['skipped']),selected=0)
    if card:
        raw=encode(card)
        (args.out/'requirements.json').write_bytes(raw)
        summary.update(selected=len(card['requirements']),card_sha256=viewer.digest(raw))
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',type=Path)
    parser.add_argument('--title')
    parser.add_argument('--selection',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    try:
        result=execute(args)
        code=0
    except (Unverified,KeyError,ValueError,TypeError,OSError,RuntimeError,OverflowError) as error:
        code,result=2,dict(reason=str(error)[:350])
    except Exception as error:
        code,result=3,dict(reason=str(error)[:350])
    print(json.dumps(dict(code=code,scope='capture',decision=['pass','finding','unverified','error'][code],**result)))
    return code


if __name__=='__main__':
    sys.exit(main())

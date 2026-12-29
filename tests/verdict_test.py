"""Independent expectations. Nonzero means an unresolved regression. Never alter the input results."""
import json, math, sys
from pathlib import Path
src=Path(sys.argv[1])
r=json.loads(src.read_bytes())
c=r['cases']
near=lambda x,y:math.isclose(x,y,rel_tol=0,abs_tol=1e-8)
ok={}
def check(name,flag): ok[name]=bool(flag)
def decision(k,n):
    d=c[k]
    return d['code']==n and (d['accepted'] is None or d['accepted']==(n==0))
a=c['D01-inside']
check('D01',decision('D01-inside',1) and a['statuses']==['fail']*3 and
      all(near(x['intersection'],8) and near(x['value'],0) for x in a['values']) and
      all(near(z,8) and near(g,0) for _,g,z in a['poses']) and a['reverse']=='fail')
check('control:free',decision('D01-free',0))
check('control:single',decision('D01-single',1) and near(c['D01-single']['values'][0]['intersection'],8))
check('control:cavity',decision('D01-cavity',0))
if 'slicer' in c['D02-m82']:
    d=c['D02-m82']
    check('D02',decision('D02-m82',1) and d['path']=='violation' and d['segments']==d['drawing_segments']==2 and near(d['feed'],.9))
    check('control:equivalent',all(decision(k,1) and near(c[k]['feed'],.9) for k in ('D02-absolute','D02-m83')))
    check('D07',all(decision(k,2) and c[k]['slicer']==2 and c[k]['path']=='unverified' for k in
                    ('D07-G2-G91','D07-G3-G91','D07-original')))
    check('control:absolute arcs',all(decision(k,0) and c[k]['segments']>1 for k in ('D07-G2-G90','D07-G3-G90')))
check('D03',all(c[k]['path']=='unverified' and c[k].get('code',2)==2 and c[k].get('slicer',2)==2
                  for k in ('D03-empty','D03-declared')))
check('control:real layer',c['D03-valid']['path']=='clear_samples')
if 'D04-1' in c:
    check('D04',all(decision(k,1) and near(c[k]['values'][0]['value'],800*math.sin(9e-7))
                    and c[k]['reversed_points']=='fail' for k in ('D04-1','D04--1')))
    check('control:flat',decision('D04-0',0))
check('D05',all(c[k]['statuses']==['pass']*3 for k in ('D05-20.05','D05-19.95')))
check('control:outside',c['D05-20.05001']['statuses']==['fail']*3)
check('D06',all(c[k]['code'] in (2,3) and c[k]['stepdiff']!='read' for k in ('D06-concat','D06-junk')))
check('control:clean',decision('D06-clean',0))
check('D08',c['D08-bool']['product']!='pass')
check('control:numeric',c['D08-valid']['product']=='pass')
if 'R01-loose-B' in c:
    check('R01',all(c[k]['code'] in (1,2) and not c[k]['accepted'] for k in ('R01-loose-B','R01-renewed-stale')))
    check('control:locked',decision('R01-pinned-A',0) and decision('R01-pinned-B',1))
    check('control:current',decision('R01-renewed-current',0))
check('control:discrete',c['R02-1']['continuous_proof'] is False and decision('R02-0.5',1)
        and near(c['R02-0.5']['values'][0]['intersection'],.4))
print(r['release'], 'unresolved:', ', '.join(k for k in ok if not ok[k]), 'controls passed:',sum(ok.values()))
sys.exit(int(not all(ok.values())))

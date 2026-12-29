'use strict';
const $=id=>document.getElementById(id), D=JSON.parse($('data').textContent), T=THREE;
const paths={
 audit:'M4 3h16v18H4z M8 8l2 2 5-4 M8 14l2 2 5-4',
 model:'M12 2 22 7.5 22 17 12 22 2 17 2 7.5Z M2 7.5 12 13 22 7.5 M12 13V22 M7 5 17 10',
 motion:'M2 7H18l-4-4M22 17H6l4 4M18 7l-4 4M6 17l4-4',
 slice:'M4 5V2h16v6M20 17v5H4v-6 M1 14 23 10 M8 18l3-3M13 18l4-4',
 diff:'M9 4H3v16h6 M15 4h6v16h-6 M12 1v22 M6 9h3M6 15h3M15 12h3',
 steps:'M2 7 12 2 22 7 12 12Z M2 12l10 5 10-5 M2 17l10 5 10-5',
 reset:'M3 4v6h6 M3 10a9 9 0 1 1 2 8', fit:'M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M8 8h8v8H8Z',
 plus:'M4 12h16M12 4v16', minus:'M4 12h16', eye:'M2 12Q12 -3 22 12Q12 27 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
 hide:'M3 3l18 18 M9 6q7-2 13 6l-3 4 M5 8l-3 4q6 8 13 6',
 rule:'M2 15 15 2l7 7L9 22Z M6 11l3 3 M9 8l2 2 M12 5l3 3',
 image:'M3 6h5l2-3h4l2 3h5v14H3Z M16 13a4 4 0 1 0-8 0 4 4 0 1 0 8 0',
 play:'M6 3l14 9-14 9Z', pause:'M7 4v16M17 4v16', search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
 edges:'M12 2 22 7.5 22 17 12 22 2 17 2 7.5Z M2 7.5 12 13 22 7.5 M12 13V22 M12 2v6 M7 10l5-2 5 2',
 next:'M4 12h16m-6-6 6 6-6 6', menu:'M3 5h18M3 12h18M3 19h18'
};
function icon(k){return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[k]+'"/></svg>'}
const el=(tag,parent,cls='',txt)=>{const a=document.createElement(tag);a.className=cls;if(txt!=null)a.textContent=txt;parent.append(a);return a};
function btn(p,t,f,k,cls='',hint=''){
 const a=el('button',p,cls);if(k)a.innerHTML=icon(k);if(t)a.append(document.createTextNode(t));
 a.title=hint||t;a.setAttribute('aria-label',a.title);a.onclick=f;return a
}
const fmt=(n,d=2)=>n.toLocaleString('ru-RU',{maximumFractionDigits:d});
const V=(...a)=>new T.Vector3(...a), center=b=>b.getCenter(V()), size=b=>b.getSize(V()), box=a=>new T.Box3(V(...a.slice(0,3)),V(...a.slice(3)));
let mode='model',pick=null,hide=new Set(),explode=0,edges=true,dims=false,axis=0,cut=.5,flip=false,move=0,idx=0,step=0,rev=2,timer=0;
const stage=$('stage'),canvas=$('scene'),ctx=$('label').getContext('2d'),world=new T.Scene(),camera=new T.OrthographicCamera();
const aim=V(),ray=new T.Raycaster(),clip=new T.Plane(),all=new T.Box3(),nodes=new Map(),layers=[],markers=new T.Group();
let yaw=.52,pitch=.78,scale=1,W,H,px,frame=0,renderer;
try{renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:true,preserveDrawingBuffer:true})}catch(e){$('alert').textContent='Для просмотра нужен WebGL. Откройте файл в Edge или Chrome с аппаратным ускорением.';throw e}
renderer.localClippingEnabled=true;
world.add(new T.HemisphereLight(0xffffff,0xc0cbd2,1.66),markers);
for(const [x,y,z,p] of [[-.5,-.65,1,1.9],[1,.7,.5,1.25],[0,-1,-.3,.28]]){
 const sun=new T.DirectionalLight(0xfffcf4,p);sun.position.set(x,y,z);world.add(sun)
}
function decode(s,C){const bin=atob(s),arr=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)arr[i]=bin.charCodeAt(i);return new C(arr.buffer)}
function make(data,color,wire=true){
 const geo=new T.BufferGeometry();
 geo.setAttribute('position',new T.BufferAttribute(decode(data[0],Float32Array),3));geo.setIndex(new T.BufferAttribute(decode(data[1],Uint32Array),1));geo.computeVertexNormals();
 const a=new T.Mesh(geo,new T.MeshStandardMaterial({color,side:T.DoubleSide,roughness:.65,metalness:.1,polygonOffset:true,polygonOffsetUnits:1,polygonOffsetFactor:1}));
 if(wire){
  const line=new T.LineSegments(new T.EdgesGeometry(geo,25),new T.LineBasicMaterial({color:0x172b32,transparent:true,opacity:.38}));
  a.add(line);a.wire=line
 }
 world.add(a);return a
}
for(const p of D.parts){
 const obj=make(p.mesh,p.color);obj.data=p;obj.box=box(p.box);nodes.set(p.id,obj);all.union(obj.box)
}
const span=size(all).length(),mid=center(all);
for(const a of nodes.values()){
 const v=center(a.box).sub(mid);
 a.shift=a.data.offset?V(...a.data.offset):v.normalize().multiplyScalar(span*.31)
}
if(D.diff)for(const [key,color] of [['a','#73858e'],['b','#62a999'],['added','#009674'],['removed','#f15b37']]){
 const d=D.diff[key];if(d){let a=make(d.mesh||d,color);a.key=key;a.box=a.geometry.boundingBox||new T.Box3().setFromObject(a);layers.push(a)}
}
const hitCache=new Map();
const current=()=>D.moves[move], sample=()=>current().samples[idx];
function visible(){return (mode==='diff'?layers:[...nodes.values()]).filter(o=>o.visible)}
function bounds(list=visible()){
 const b=new T.Box3();for(const a of list){a.updateMatrixWorld();b.union(a.box.clone().applyMatrix4(a.matrixWorld))}return b.isEmpty()?all.clone():b
}
function direction(){return V(Math.sin(yaw)*Math.cos(pitch),-Math.cos(yaw)*Math.cos(pitch),Math.sin(pitch))}
function fit(list){
 const b=bounds(list);
 if(!list&&mode==='motion'){
  const m=current().motion,keys=current().moving||[m.moving],axis=V(...m.axis).normalize(),pivot=V(...m.pivot);
  for(const s of current().samples){
   const mat=new T.Matrix4();
   if(m.kind==='rotation')mat.makeTranslation(...m.pivot).multiply(new T.Matrix4().makeRotationAxis(axis,s.q*Math.PI/180)).multiply(new T.Matrix4().makeTranslation(...pivot.clone().negate().toArray()));
   else mat.makeTranslation(...axis.clone().multiplyScalar(s.q).toArray());
   for(const key of keys)b.union(nodes.get(key).box.clone().applyMatrix4(mat))
  }
 }
 aim.copy(center(b));
 const f=direction(),h=V(0,0,1).cross(f).normalize(),u=f.clone().cross(h),s=size(b);
 const project=v=>Math.abs(v.x*s.x)+Math.abs(v.y*s.y)+Math.abs(v.z*s.z);
 scale=Math.max(.001,Math.min(W*.85/project(h),H*.76/project(u)));if(mode==='motion'&&current().moving&&W>540)scale*=1.06;draw()
}
function draw(){if(!frame)frame=requestAnimationFrame(render)}
function render(){
 frame=0;camera.up.set(0,0,1);
 const r=Math.max(span,1,W/scale,H/scale,aim.distanceTo(mid));
 camera.position.copy(aim).addScaledVector(direction(),r*3);camera.lookAt(aim);
 Object.assign(camera,{left:-W/scale/2,right:W/scale/2,top:H/scale/2,bottom:-H/scale/2,near:.001,far:r*8});
 camera.updateProjectionMatrix();renderer.render(world,camera);ctx.clearRect(0,0,W,H);
 const project=p=>{const a=p.clone().project(camera);return [(1+a.x)*W/2,(1-a.y)*H/2]};
 const path=(a,b,c,width=1)=>{ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.lineWidth=width;ctx.strokeStyle=c;ctx.stroke()};
 function caption(p,t,color='#243940'){
  ctx.font='600 12px Segoe UI, sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
  const w=ctx.measureText(t).width+14,x=Math.max(w/2+3,Math.min(W-w/2-3,p[0])),y=Math.max(14,Math.min(H-15,p[1]));
  ctx.beginPath();ctx.roundRect(x-w/2,y-11,w,22,5);ctx.fillStyle=color;ctx.fill();ctx.fillStyle='#fff';ctx.fillText(t,x,y)
 }
 let c=[W>540?52:39,H-(W>540?56:91)];
 for(const [i,col] of ['#bf5042','#148266','#386ab4'].entries()){
  const a=V().setComponent(i,1).transformDirection(camera.matrixWorldInverse),p=[c[0]+a.x*26,c[1]-a.y*26];
  path(c,p,col,2);ctx.font='bold 11px Segoe UI';ctx.textAlign='center';ctx.fillStyle=col;ctx.fillText('XYZ'[i],p[0]+a.x*9,p[1]-a.y*9+3)
 }
 if(dims&&visible().length){
  const b=bounds(pick&&nodes.get(pick).visible?[nodes.get(pick)]:visible()),s=size(b);
  for(let i=0;i<3;i++){
   const a=b.min.clone();if(i===0)a.y=b.max.y;
   const q=a.clone().setComponent(i,b.max.getComponent(i));
   const u=project(a),v=project(q);if(Math.hypot(u[0]-v[0],u[1]-v[1])<10)continue;
   path(u,v,'#066556',1.6);caption(project(a.lerp(q,.5)),'XYZ'[i]+'  '+fmt(s.getComponent(i),3)+' мм','#086756')
  }
 }
 if(mode==='audit')pinCheck(project,path,caption);
 if(mode==='motion'&&!current().moving&&sample().closest_mm){
  const s=sample(),[a,b]=s.closest_mm.map(x=>project(V(...x))),col=s.bad?'#c73c25':'#116855';
  path(a,b,col,3);ctx.beginPath();ctx.arc(...a,6,0,Math.PI*2);ctx.fillStyle=col;ctx.fill();ctx.lineWidth=2;ctx.strokeStyle='white';ctx.stroke();
  const end=[a[0]+(a[0]<W/2?55:-55),a[1]-46];path(a,end,col,1.5);
  caption(end,s.volume_mm3>0?'∩ '+fmt(s.volume_mm3,4)+' мм³':fmt(s.gap_mm,4)+' мм',col)
 }
}
function resize(){
 W=stage.clientWidth;H=stage.clientHeight;px=Math.min(devicePixelRatio,2);
 renderer.setPixelRatio(px);renderer.setSize(W,H,false);
 $('label').width=W*px;$('label').height=H*px;ctx.setTransform(px,0,0,px,0,0);fit()
}
function setView(y,p){yaw=y;pitch=p;fit();for(const b of $('views').children)b.classList.toggle('on',b.y===y&&b.p===p)}
function zoom(f){scale=Math.max(.0001,Math.min(1e6,scale*f));draw()}
canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.0012))};
canvas.oncontextmenu=e=>e.preventDefault();
const fingers=new Map();let moved=0;
canvas.onpointerdown=e=>{fingers.set(e.pointerId,e);canvas.setPointerCapture(e.pointerId);moved=fingers.size>1?10:0};
canvas.onpointermove=e=>{
 const a=fingers.get(e.pointerId);if(!a)return;
 const dx=e.clientX-a.clientX,dy=e.clientY-a.clientY;moved+=Math.abs(dx)+Math.abs(dy);
 if(fingers.size>1){
  const other=[...fingers.values()].find(x=>x!==a),dist=p=>Math.max(1,Math.hypot(p.clientX-other.clientX,p.clientY-other.clientY));zoom(dist(e)/dist(a))
 }else if(a.button===2||a.shiftKey||a.button===1){
  aim.addScaledVector(V().setFromMatrixColumn(camera.matrixWorld,0),-dx/scale).addScaledVector(V().setFromMatrixColumn(camera.matrixWorld,1),dy/scale)
 }else{
  yaw-=dx*.009;pitch=Math.max(-1.5707,Math.min(1.5707,pitch+dy*.009));
  for(const b of $('views').children)b.classList.remove('on')
 }
 fingers.set(e.pointerId,e);draw()
};
canvas.onpointercancel=e=>fingers.delete(e.pointerId);
canvas.onpointerup=e=>{
 fingers.delete(e.pointerId);
 if(moved>4||e.button!==0||!['model','slice'].includes(mode))return;
 const r=canvas.getBoundingClientRect();ray.setFromCamera(new T.Vector2((e.clientX-r.left)/W*2-1,1-(e.clientY-r.top)/H*2),camera);
 const h=ray.intersectObjects(visible(),false).find(h=>mode!=='slice'||clip.distanceToPoint(h.point)>=0);
 choose(h?.object.data.id||null,false)
};
canvas.ondblclick=()=>{if(pick)fit([nodes.get(pick)])};
let cutLine;
function section(){
 if(cutLine){world.remove(cutLine);cutLine.geometry.dispose();cutLine.material.dispose();cutLine=null}
 if(mode!=='slice')return;
 const value=all.min.getComponent(axis)+size(all).getComponent(axis)*cut;
 clip.normal.set(0,0,0).setComponent(axis,flip?1:-1);clip.constant=flip?-value:value;
 const segments=[];
 for(const a of visible()){
  const pos=a.geometry.attributes.position.array,id=a.geometry.index.array;
  for(let i=0;i<id.length;i+=3){
   const f=id[i]*3,g=id[i+1]*3,h=id[i+2]*3,da=pos[f+axis]-value,db=pos[g+axis]-value,dc=pos[h+axis]-value;
   if((da<0)===(db<0)&&(db<0)===(dc<0))continue;
   function edge(p,q,x,y){
    if((x<0)===(y<0))return;const t=x/(x-y);
    for(let j=0;j<3;j++)segments.push(pos[p+j]+t*(pos[q+j]-pos[p+j]))
   }
   edge(f,g,da,db);edge(g,h,db,dc);edge(h,f,dc,da)
  }
 }
 const geo=new T.BufferGeometry();geo.setAttribute('position',new T.Float32BufferAttribute(segments,3));
 cutLine=new T.LineSegments(geo,new T.LineBasicMaterial({color:0xe75618,depthTest:false,transparent:true}));cutLine.renderOrder=10;world.add(cutLine)
}
function style(a,opacity){
 a.material.transparent=opacity<1;a.material.opacity=opacity;a.material.depthWrite=opacity===1;
 a.material.clippingPlanes=mode==='slice'?[clip]:[];
 a.wire.visible=edges;a.wire.material.clippingPlanes=a.material.clippingPlanes;
 a.wire.material.opacity=opacity===1?.36:.18
}
// Requirements are computed by the kernel. This panel only displays the project inputs and measurements.
const audit=D.audit;
const stateName={pass:'Выполнено',fail:'Нарушение',unverified:'Не проверено'};
const changeName={new:'Новое нарушение',fixed:'Устранено',persistent:'Сохранилось',same:'Без изменений',
 lost:'Нет подтверждения',confirmed:'Подтверждено',detected:'Выявлено'};
const gateName={pass:'По карте выполнено',fail:'Нужна правка',unverified:'Нужна проверка'};
const tones={pass:'#148261',fail:'#d8492b',unverified:'#97621b'};
const priority=c=>({new:0,fixed:1,detected:2,persistent:3,lost:4,confirmed:5,same:6})[c.change]+
 (c.rule.level==='wish'?20:0)+(c.now.status==='pass'&&c.change!=='fixed'?3:0);
const sorted=audit?[...audit.checks].sort((a,b)=>priority(a)-priority(b)):[];
let check=sorted[0],solo=false,ghost=false,filter='all';
const oldEdges=new Map();
function showPrevious(){
 for(const o of oldEdges.values())o.visible=false;
 if(mode!=='audit'||!ghost)return;
 for(const id of check.now.ids){
  if(!oldEdges.has(id)){
   const a=make(audit.outlines[id].mesh,'#127793');
   a.material.colorWrite=false;a.material.depthWrite=false;
   a.wire.material.color.set('#0475ba');a.wire.material.opacity=.95;
   a.wire.material.depthTest=false;a.wire.renderOrder=15;
   oldEdges.set(id,a)
  }
  oldEdges.get(id).visible=true
 }
}
function paintCheck(key,a){
 const focus=check.now.ids.includes(key),has=check.now.ids.length>0;
 a.visible=!solo||focus;
 const bad=audit.checks.some(c=>c.rule.level==='required'&&c.now.status==='fail'&&c.now.ids.includes(key));
 if(focus){
  a.material.color.set(check.now.status==='pass'?'#34b98a':check.now.status==='unverified'?'#f2b25d':'#fa5f35');
  a.material.emissive.set(check.now.status==='pass'?'#054737':'#862509')
 }else if(bad&&!has)a.material.color.set('#ec6242');
 if(has&&!focus)style(a,.39)
}
function pinCheck(project,path,caption){
 const ids=check.now.ids;
 if(!ids.length)return;
 const b=bounds(ids.map(key=>nodes.get(key))),p=project(center(b));
 const c=tones[check.now.status],u=p[0]<W/2?1:-1;
 let end=[p[0]+u*50,p[1]+(p[1]<H*.38?60:-60)];
 const metric=check.now.value===null?stateName[check.now.status]:reading(check.now);
 path(p,end,c,1.8);
 ctx.beginPath();ctx.arc(...p,5,0,Math.PI*2);ctx.fillStyle=c;ctx.fill();ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.stroke();
 caption(end,check.rule.id+'   '+metric,c)
}
function reading(s){
 if(s.value===null)return '—';
 return fmt(s.value,5)+' '+s.unit
}
function summaryText(c){
 const r=c.rule,m=c.now,lim=r.limit;
 if(lim&&lim.lock!=null)return 'Эталон ± '+fmt(lim.lock,6)+' '+m.unit;
 if(lim&&lim.value!=null)return fmt(lim.value,6)+' ± '+fmt(lim.tol,6)+' '+m.unit;
 if(lim)return [lim.min!=null?'≥ '+fmt(lim.min,6):'',lim.max!=null?'≤ '+fmt(lim.max,6):''].filter(Boolean).join(' и ')+' '+m.unit;
 if(r.kind==='group_travel')return 'Проверка пар между группами · '+r.moving.length+' × '+r.fixed.length;
 if(r.kind==='form')return 'Сумма объёмов двух разностей с эталоном < 0,001 мм³';
 if(r.kind==='no_overlap')return 'Без пересечения объёмов. Касание разрешено.';
 if(r.kind==='inventory')return 'Состав по именам и количеству';
 if(r.kind==='count')return 'Нужно '+r.target+' шт.';
 if(r.kind==='gap'||r.kind==='travel')return r.min_mm?'Зазор ≥ '+fmt(r.min_mm,6)+' мм':'Без касаний и пересечений';
 return 'Требуется подтверждение'
}
function selectCheck(c){
 check=c;ghost=false;solo=false;document.body.classList.remove('showL');
 sync();auditList();panel();fit();right.scrollTop=0
}
function auditList(){
 const root=$('requirements'),prior=root.querySelector('.check-list')?.scrollTop||0;
 root.replaceChildren();
 const h=el('div',root,'pad'),top=el('div',h,'line');
 el('h2',top,'','Требования');el('span',top,'count',sorted.length);
 const tabs=el('div',h,'filters');
 for(const [key,title] of [['all','Все'],['fail','Нарушены'],['unverified','Нет данных'],['changed','Изменения']]){
  btn(tabs,title,()=>{
   filter=key;const first=sorted.find(matches);if(first)selectCheck(first);else auditList()
  },'',filter===key?'on':'')
 }
 function matches(c){return filter==='all'||filter===c.now.status||filter==='changed'&&!['same','persistent'].includes(c.change)}
 const area=el('div',root,'check-list');
 for(const level of ['required','wish']){
  const rows=sorted.filter(c=>c.rule.level===level&&matches(c));
  if(!rows.length)continue;
  el('h3',area,'',level==='required'?'Обязательные':'Пожелания');
  for(const c of rows){
   const b=btn(area,'',()=>selectCheck(c),'','check-item '+c.now.status+(c===check?' selected':''),c.rule.label);
   b.dataset.id=c.rule.id;
   el('i',b,'signal',{pass:'✓',unverified:'?',fail:'!'}[c.now.status]);
   const line=el('span',b);
   el('strong',line,'',c.rule.label);
   const desc=c.change==='same'?stateName[c.now.status]:changeName[c.change];
   el('small',line,'',c.rule.id+'  ·  '+desc);
   if(c===check)b.setAttribute('aria-current','true')
  }
 }
 if(!area.children.length)note(area,'Нет требований в этом фильтре.');
 area.scrollTop=prior;
 const foot=el('div',root,'foot');
 el('div',foot,'mute','Карта  ·  '+audit.card_sha256.slice(0,12));
 el('div',foot,'mute','Эталон  ·  '+audit.reference.sha256.slice(0,12))
}
function auditPanel(){
 $('subtitle').textContent=audit.previous.file+'  →  '+D.file;
 const a=group('Обязательные'),g=audit.required;
 el('h2',a,'gate '+audit.gate,gateName[audit.gate]);
 const pills=el('div',a,'pills');
 for(const [key,name] of [['pass','Готово'],['fail','Ошибки'],['unverified','Открыто']]){
  const p=el('div',pills,key);el('b',p,'',g[key]);el('small',p,'',name)
 }
 const changes=audit.checks.filter(t=>t.rule.level==='required').map(t=>t.change);
 const num=x=>changes.filter(t=>t===x).length;
 note(a,'Новых нарушений — '+num('new')+' · Устранено — '+num('fixed'));
 const c=check,r=c.rule,m=c.now;
 const p=group(r.id+'  /  '+(r.level==='required'?'Обязательно':'Пожелание'));
 el('h2',p,'',r.label);
 el('div',p,'flag '+m.status,c.change==='new'?'Новое нарушение':stateName[m.status]+' · '+changeName[c.change]);
 const desc=summaryText(c);note(p,desc);
 if(r.kind==='position')note(p,'Центр габаритов по оси '+r.axis);
 if(m.reason)note(p,m.reason);
 if(m.value!==null||c.before.value!==null){
  const pair=el('div',p,'values');
  for(const [tag,o] of [['Было',c.before],['Стало',m]]){
   const line=el('div',pair);el('small',line,'mute',tag);el('b',line,o.status,reading(o))
  }
  if(m.delta!=null&&r.limit?.lock!=null)row(p,'От эталона',(m.delta>0?'+':'')+fmt(m.delta,5)+' '+m.unit);
  if(m.expected!=null)row(p,r.limit?.lock!=null||r.kind==='inventory'?'Эталон':'Цель',fmt(m.expected,5)+' '+m.unit);
  if(m.intersection>0)row(p,['group_travel','travel'].includes(r.kind)?'Макс. пересечение':'Пересечение',fmt(m.intersection,4)+' мм³');
  if(m.contact==='touch'&&r.kind!=='no_overlap')note(p,'Касание недопустимо.');
  if(r.kind==='inventory')for(const [k,label] of [['missing','Не хватает'],['extra','Добавлено']]){
   for(const [name,n] of Object.entries(m[k]||{}))note(p,label+' · '+name+' × '+n)
  }
  if(m.samples){
   note(p,'Минимальный зазор по отсчётам. Положений — '+m.samples+'. Непрерывность не доказана.');
   if(m.unresolved)note(p,'Пробелы в проверке — '+m.unresolved);
   if(m.first_q!=null)row(p,'Первое нарушение',fmt(m.first_q,6)+(r.law.kind==='rotation'?'°':' мм'))
  }
 }
 if(c.before.reason&&m.reason!==c.before.reason)note(p,'Ранее · '+c.before.reason);
 if(m.ids.length){
  const parts=el('div',p,'refs');
  for(const key of m.ids)el('span',parts,'',nodes.get(key).data.name);
  if(m.move!=null)btn(p,'Показать ход',()=>{
   move=m.move;switchMode('motion');
   const slider=right.querySelector('input[type=range]');
   slider.value=m.first_bad??0;slider.oninput()
  },'motion','full action');
  if(c.before.ids.length&&m.ids.every(id=>audit.outlines[id])){
   const compare=btn(p,ghost?'Скрыть прежний контур':'Показать прежний контур',()=>{
    ghost=!ghost;sync();panel()
   },'diff','full');
   compare.setAttribute('aria-pressed',String(ghost));
   if(ghost)note(p,'Синим показаны рёбра предыдущей редакции в общих осях STEP.')
  }
  btn(p,solo?'Вся сборка':'Только эти детали',()=>{solo=!solo;sync();panel();fit()},'fit','full')
 }
 const info=group('Область проверки');
 if(audit.note)note(info,audit.note);
 note(info,'Пожелания не блокируют приёмку. Нарушено — '+audit.wish.fail+', без проверки — '+audit.wish.unverified+'.');
 const data=el('details',info,'trace');el('summary',data,'','Файлы и версии');
 for(const [label,o] of [['Эталон',audit.reference],['Было',audit.previous],['Стало',D]]){
  note(data,label+' · '+o.file);el('small',data,'mute',o.sha256)
 }
 el('small',data,'mute','Карта · '+audit.card_sha256)
}

function sync(){
 const s=mode==='motion'?sample():null;
 for(const [key,a] of nodes){
  a.position.set(0,0,0);a.quaternion.identity();a.visible=!hide.has(key)&&mode!=='diff';
  if(mode==='steps')a.visible=D.steps.slice(0,step+1).some(l=>l.ids.includes(key));
  if(mode==='model')a.position.copy(a.shift).multiplyScalar(explode);
  if(s){
   const m=current().motion;a.visible=current().ids.includes(key);
   if(current().moving?current().moving.includes(key):m.moving===key){
    const u=V(...m.axis).normalize(),p=V(...m.pivot);
    if(m.kind==='rotation'){a.quaternion.setFromAxisAngle(u,s.q*Math.PI/180);a.position.copy(p).sub(p.clone().applyQuaternion(a.quaternion))}
    else a.position.copy(u).multiplyScalar(s.q)
   }
  }
  const hi=pick===key||(mode==='steps'&&D.steps[step].ids.includes(key));
  a.material.color.set(s&&current().motion.moving===key?(s.bad?'#f58762':'#6aa787'):a.data.color);
  const alarm=s?.pairs?.some((v,i)=>v.bad&&current().pairs[i].ids.includes(key));
  a.material.emissive.set(alarm?'#762005':hi?'#11644d':'#000000');
  style(a,s&&!current().moving&&current().motion.moving!==key?.31:1);
  if(mode==='audit')paintCheck(key,a)
 }
 for(const hit of hitCache.values())hit.visible=false;
 if(s?.hit){
  if(!hitCache.has(s)){
   let h=make(s.hit,'#ff3300',false);h.material.emissive.set('#cb1400');h.material.depthTest=false;h.material.transparent=true;h.renderOrder=12;hitCache.set(s,h)
  }
  hitCache.get(s).visible=true
 }
 for(const a of layers){
  a.visible=mode==='diff'&&(rev===2?a.key!=='b':a.key===(rev?'b':'a'));
  style(a,rev===2&&a.key==='a'?.19:1)
 }
 showPrevious();section();draw()
}
const tree=$('tree'),right=$('right');
function choose(key,expand=true){
 if(!['model','slice'].includes(mode))return;
 pick=key;if(key)hide.delete(key);document.body.classList.remove('showL');sync();list();panel();
 if(expand&&key&&mode==='model')fit([nodes.get(key)])
}
function list(){
 if(mode==='audit')return auditList();
 const q=$('filter').value.toLowerCase(),groups=new Map();
 const closed=new Set([...tree.children].filter(x=>!x.open).map(x=>x.dataset.name)),top=tree.scrollTop;
 tree.replaceChildren();
 const focus=mode==='motion'?current().ids:mode==='diff'?[D.diff.target].filter(Boolean):null;
 for(const [id,a] of nodes){
  const p=a.data;
  if(focus?.length&&!focus.includes(id))continue;
  if(![p.name,p.source,p.group,id].join(' ').toLowerCase().includes(q))continue;
  if(!groups.has(p.group))groups.set(p.group,[]);groups.get(p.group).push(a)
 }
 for(const [name,parts] of groups){
  const group=el('details',tree);group.dataset.name=name;group.open=!closed.has(name)||!!q;
  el('span',el('summary',group,'',name),'',parts.length);
  for(const a of parts){
   const p=a.data,can=['model','slice'].includes(mode),active=p.id===pick||mode==='steps'&&D.steps[step].ids.includes(p.id);
   const item=el('div',group,'item'+(active?' active':'')+(!a.visible&&mode!=='diff'?' hidden':''));
   const main=btn(item,'',()=>choose(p.id),'','',p.source+' · '+p.id);main.disabled=!can;
   el('i',main,'swatch').style.background=p.color;el('span',main,'',p.name);
   if(can)btn(item,'',()=>{if(hide.has(p.id))hide.delete(p.id);else{hide.add(p.id);if(pick===p.id)pick=null}refresh()},a.visible?'eye':'hide','',(a.visible?'Скрыть ':'Показать ')+p.name)
  }
 }
 if(!groups.size)el('p',tree,'note','Совпадений нет');
 tree.scrollTop=top;
 $('shown').textContent=mode==='diff'?'Сравнение A / B':'Видно '+visible().length+' из '+nodes.size;
 $('show').hidden=false;$('show').style.display=['model','slice'].includes(mode)?'':'none'
}
function refresh(reframe=false){sync();list();panel();if(reframe)fit()}
function group(title){const p=el('section',right);if(title)el('h3',p,'',title);return p}
function note(p,t){return el('p',p,'note',t)}
function row(p,k,v){const r=el('div',p,'row');el('span',r,'',k);return el('strong',r,'',v)}
function stat(p,k,u){const r=el('div',p,'stat');const b=el('b',r,'',k);el('span',r,'',u);return b}
function range(p,n,max,f,label){
 const a=el('input',p);a.type='range';a.min=0;a.max=max;a.step=1;a.value=n;a.setAttribute('aria-label',label);
 a.oninput=()=>f(+a.value);return a
}
function scaleLabels(p,l,r){let q=el('div',p,'scale');el('span',q,'',l);el('span',q,'',r)}
function segments(p,labels,n,f){
 const line=el('div',p,'seg');
 labels.forEach((v,i)=>btn(line,v,()=>f(i),'',i===n?'on':''))
}
function sequence(p,n,max,f,label,titles){
 const slider=range(p,n,max,i=>{stop();f(i)},label);
 scaleLabels(p,...titles);
 const line=el('div',p,'pair');
 const play=btn(line,'Пуск',()=>{if(timer){stop();return}if(+slider.value===max)f(0);
  play.innerHTML=icon('pause')+'Пауза';timer=setInterval(()=>{let i=+slider.value+1;f(i);if(i>=max)stop()},mode==='steps'?1150:current().moving?Math.max(28,Math.min(95,3000/max)):95)
 },'play','full action');play.id='play';play.disabled=!max;
 const nxt=btn(line,'Шаг',()=>{stop();f((+slider.value+1)%(max+1))},'next','full');nxt.disabled=!max;
 return slider
}
function stop(){if(timer){clearInterval(timer);timer=0;if($('play'))$('play').innerHTML=icon('play')+'Пуск'}}
function groupPanel(m){
 const name=id=>nodes.get(id).data.name;
 const title=pair=>pair.ids.map(name).join(' / ');
 const rows=m.samples,unit=m.motion.kind==='rotation'?'°':' мм';
 const p=group('Движение группы'),select=el('select',p);
 select.setAttribute('aria-label','Сценарий движения');
 D.moves.forEach((v,i)=>{el('option',select,'',v.label).value=i});
 select.value=move;
 select.onchange=()=>{move=+select.value;idx=0;refresh(true)};
 const angle=stat(p,'',unit.trim()),mark=el('div',p,'badge');
 const slider=sequence(p,idx,rows.length-1,show,'Положение механизма',[fmt(rows[0].q)+unit,fmt(rows.at(-1).q)+unit]);
 const line=el('div',p,'pair');
 btn(line,'В начало',()=>{stop();show(0)},'','full');
 btn(line,'В конец',()=>{stop();show(rows.length-1)},'','full');
 const bad=rows.findIndex(s=>s.bad);
 if(bad>=0)btn(p,'Первый отсчёт с ошибкой',()=>{stop();show(bad)},'next','full danger');
 const q=group('Измерения по STEP');
 const total=row(q,'Минимум по группе',''),sum=row(q,'Сумма пересечений','');
 const pos=row(q,'Положение','');
 const chosen=el('select',q);chosen.setAttribute('aria-label','Проверяемая пара');
 el('option',chosen,'','Авто · критическая пара').value='-1';
 for(const [i,r] of m.pairs.entries())el('option',chosen,'',title(r)).value=i;
 chosen.onchange=()=>show(idx);
 const desc=note(q,''),gap=row(q,'Зазор пары',''),volume=row(q,'Пересечение',''),rule=note(q,'');
 const fail=note(q,'');
 const text={free:'Зазор соблюдён',touch:'Касание',low:'Малый зазор',overlap:'Столкновение',missing_contact:'Нет требуемого контакта'};
 function show(i){
  idx=i;slider.value=i;const s=rows[i];
  angle.textContent=fmt(s.q,6);
  $('subtitle').textContent=m.label+' · '+fmt(s.q,6)+unit;
  const partial=m.require_all && m.outside.length>0;
  mark.className='badge'+(s.bad||partial?' bad':'');
  mark.textContent=s.bad?text[s.kind]:partial?'Неполный состав группы':s.kind==='touch'?'Допустимое касание':'Положение свободно';
  total.textContent=fmt(s.gap_mm,5)+' мм';sum.textContent=fmt(s.volume_mm3,5)+' мм³';
  pos.textContent=(i+1)+' / '+rows.length;
  const j=+chosen.value<0?s.pair:+chosen.value;
  const pair=m.pairs[j],hit=s.pairs[j];
  desc.textContent=title(pair);
  gap.textContent=fmt(hit.gap_mm,5)+' мм';volume.textContent=fmt(hit.volume_mm3,5)+' мм³';
  rule.textContent=text[hit.kind]+' · '+(pair.contact_at.length?'контакт только '+pair.contact_at.map(v=>v==='start'?'в начале':'в конце').join(' и '):
   pair.allow_touch?'касание разрешено':pair.min_mm?'минимум '+fmt(pair.min_mm,6)+' мм':'без касания');
  rule.classList.toggle('warn',hit.bad);
  fail.textContent=s.pairs.flatMap((v,k)=>v.bad?[title(m.pairs[k])+' · '+text[v.kind]]:[]).join(' · ');
  fail.hidden=!s.bad;fail.classList.toggle('warn',s.bad);
  sync()
 }
 const parts=group('Проверено пар · '+m.pairs.length);
 note(parts,'Движутся вместе — '+m.moving.map(name).join(', '));
 note(parts,'Неподвижны — '+m.fixed.map(name).join(', '));
 if(m.coverage){
  const c=m.coverage;
  note(parts,'Включено деталей '+c.included+' из '+c.total+' · пар между группами '+c.cross_pairs+' · измерений '+c.measurements);
 }
 if(m.require_all && m.outside.length)note(q,'Неполный состав группы. Требуются все детали STEP.').classList.add('warn');
 if(m.outside.length)note(parts,'Вне проверки — '+m.outside.map(name).join(', ')).classList.add('warn');
 note(parts,'Проверены отсчёты между группами. Внутренние пары и непрерывность хода не проверялись.');
 show(idx)
}

function panel(){
 stop();right.replaceChildren();
 $('cap').textContent=D.subtitle;$('name').textContent=D.title;
 $('subtitle').textContent=({model:'Компонентов — '+nodes.size+'   /   Тел — '+D.parts.reduce((n,a)=>n+a.solids,0),slice:'Сечение · по сетке STEP',steps:'Поэтапный показ',motion:'Движение · выбранная пара',diff:'Сравнение · общие оси'})[mode];
 if(mode==='audit')return auditPanel();
 if(mode==='model'||mode==='slice'){
  const p=group(pick?'Компонент':'Габариты сборки'),a=nodes.get(pick);
  if(a){el('h2',p,'',a.data.name);el('p',p,'note',a.data.source)}
  const b=size(a?a.box:all);
  for(const [i,t] of ['Ширина X','Глубина Y','Высота Z'].entries())row(p,t,fmt(b.getComponent(i),3)+' мм');
  if(a){
   row(p,'Объём тел',fmt(a.data.volume/1000,3)+' см³');
   btn(p,'Изолировать',()=>{hide=new Set([...nodes.keys()].filter(k=>k!==pick));refresh(true)},'fit','full');
   btn(p,'Вернуться к сборке',()=>{hide.clear();pick=null;refresh(true)},'reset','full')
  }else note(p,'Исходные размеры по осям STEP. Выберите деталь на модели или в списке.')
  if(D.library){
   const lib=D.library;
   const item=a&&lib.bom.find(x=>x.parts.includes(a.data.source));
   if(item){
    const c=group('Карточка компонента');
    el('h2',c,'',item.name);
    note(c,item.level+' · '+item.source);
    note(c,item.limit);
    if(item.url){
     const link=el('a',c,'note','Открыть источник размеров ↗');
     link.href=item.url;link.target='_blank';link.rel='noopener noreferrer'
    }
   }else if(!a){
    const c=group('Узел · '+lib.card.recipe);
    note(c,lib.origin);
    for(const entry of lib.bom)note(c,entry.name+' × '+entry.quantity+' '+entry.unit);
    note(c,lib.manual);
    btn(c,'Требования · '+audit.required.pass+' из '+(audit.required.pass+audit.required.fail+audit.required.unverified),()=>switchMode('audit'),'audit','full')
   }
  }

  if(mode==='model'&&nodes.size>1){
   const q=group('Разнесённый вид'),out=stat(q,fmt(explode*100,0),'%');
   const slider=range(q,explode*100,100,t=>{explode=t/100;out.textContent=t;toggle.lastChild.textContent=t?'Собрать обратно':'Разнести детали';sync();fit()},'Разнос деталей');
   scaleLabels(q,'Собрано','Разнесено');
   const toggle=btn(q,explode?'Собрать обратно':'Разнести детали',()=>{slider.value=explode?0:80;slider.oninput()},'steps','full');
   if(D.moves.length){
    const m=group('Проверки движения');
    D.moves.forEach((d,i)=>btn(m,d.label,()=>{move=i;switchMode('motion')},'motion','full '+(d.status==='violation'?'danger':'')))
   }
  }else if(mode==='slice'){
   const q=group('Плоскость сечения');
   segments(q,['X','Y','Z'],axis,n=>{axis=n;cut=.5;refresh()});
   const val=()=>fmt(all.min.getComponent(axis)+size(all).getComponent(axis)*cut,3);
   const out=stat(q,val(),'мм');
   range(q,Math.round(cut*1000),1000,t=>{cut=t/1000;out.textContent=val();section();draw()},'Положение сечения');
   btn(q,'Сменить сторону',()=>{flip=!flip;section();draw()},'motion','full');
   note(q,'Оранжевая линия показывает контур среза сетки. Точный размер берите из модели.')
  }
 }else if(mode==='motion'){
  if(current().moving)return groupPanel(current());
  const m=current(),unit=m.motion.kind==='rotation'?'°':'мм',rows=m.samples;
  const p=group('Сценарий'),select=el('select',p);select.setAttribute('aria-label','Сценарий движения');
  D.moves.forEach((t,i)=>{const a=el('option',select,'',t.label);a.value=i});select.value=move;
  select.onchange=()=>{move=+select.value;idx=0;refresh(true)};
  const bad=rows.findIndex(s=>s.bad),qLabel=stat(p,'',unit);
  const mark=el('div',p,'badge');
  const q=group('Измерение'),gap=row(q,'Зазор',''),vol=row(q,'Пересечение',''),pos=row(q,'Отсчёт','');
  row(q,'Минимум по заданию',fmt(m.min_mm,4)+' мм');
  const ruler=el('div',q);ruler.id='ruler';
  const drawAt=i=>{
   idx=i;slider.value=i;const s=rows[i];qLabel.textContent=fmt(s.q,6);
   mark.className='badge'+(s.bad?' bad':'');
   mark.textContent=s.bad?({overlap:'Столкновение',touch:'Касание',low:'Малый зазор'})[s.kind]:(s.kind==='touch'?'Допустимое касание':'Положение свободно');
   gap.textContent=fmt(s.gap_mm,6)+' мм';vol.textContent=fmt(s.volume_mm3,6)+' мм³';pos.textContent=(i+1)+' / '+rows.length;
   [...ruler.children].forEach((a,j)=>a.classList.toggle('current',j===i));sync()
  };
  const slider=sequence(p,idx,rows.length-1,drawAt,'Положение механизма',[fmt(rows[0].q)+' '+unit,fmt(rows.at(-1).q)+' '+unit]);
  rows.forEach((s,i)=>btn(ruler,'',()=>{stop();drawAt(i)},'',s.bad?'err':'',fmt(s.q,6)+' '+unit));
  if(bad>=0)btn(q,'Первый отсчёт с ошибкой',()=>{stop();drawAt(bad)},'next','full danger');
  const msg=note(q,'Измеренные положения. Шаг переменный. Непрерывный ход не подтверждён.');
  if(m.unresolved.length){msg.classList.add('warn');msg.textContent+=' Интервалов без полного вывода — '+m.unresolved.length+'.'}
  const h=group('Участники');note(h,m.ids.map(k=>nodes.get(k).data.name).join('  /  '));drawAt(idx)
 }else if(mode==='steps'){
  const a=group('Этапы сборки'),title=el('h2',a),msg=note(a,''),b=group('Порядок показа');
  function show(n){
   slider.value=step=n;title.textContent=(n+1)+' / '+D.steps.length+' · '+D.steps[n].title;msg.textContent=D.steps[n].note;
   [...b.querySelectorAll('button')].forEach((x,i)=>x.classList.toggle('on',n===i));sync();list()
  }
  const slider=sequence(a,step,D.steps.length-1,show,'Этап',['Начало','Сборка']);
  D.steps.forEach((s,i)=>btn(b,(i+1)+'  '+s.title,()=>{stop();show(i)},'','full'));
  note(b,'Иллюстрация по карте. Возможность и порядок физического монтажа здесь не проверяются.');show(step)
 }else{
  const d=D.diff,a=group('Сравнение STEP');
  el('h2',a,'',d.target?nodes.get(d.target).data.name:D.file);
  note(a,d.name);segments(a,['A','B','Разница'],rev,n=>{rev=n;refresh()});
  const q=group('Баланс объёмов');
  row(q,'A · исходная',fmt(d.a.volume,3)+' мм³');row(q,'B · вторая',fmt(d.b.volume,3)+' мм³');
  row(q,'− Убрано',fmt(d.stats.removed.volume_mm3,4)+' мм³').className='cut';
  row(q,'+ Добавлено',fmt(d.stats.added.volume_mm3,4)+' мм³').className='plus';
  note(q,d.stats.equal_within_tolerance?'Разница менее 0,001 мм³.':'Оранжевый — только A. Зелёный — только B. Общая система координат без автосовмещения.');
  const p=group('Сдвиг центра габаритов'),delta=center(box(d.b.box)).sub(center(box(d.a.box)));
  row(p,'X / Y / Z',delta.toArray().map(i=>fmt(Math.abs(i)<1e-6?0:i,3)).join(' / ')+' мм')
 }
 el('div',right,'info','STEP  /  мм     ·     SHA-256  '+D.sha256.slice(0,12)+'…')
}
function switchMode(next){
 document.body.classList.toggle('audit',next==='audit');
 $('toggleL').innerHTML=icon('menu')+(next==='audit'?' Проверки':' Состав');
 solo=false;ghost=false;right.scrollTop=0;
 stop();mode=next;pick=null;hide.clear();explode=D.library&&next==='model' ? .65 : 0;idx=0;step=0;axis=0;cut=.5;flip=false;rev=2;dims=false;
 $('filter').value='';ruler.classList.remove('on');document.body.classList.remove('showL');
 for(const b of $('modes').children)b.classList.toggle('active',b.dataset.mode===mode);
 refresh();
 const view=D.library&&next==='model'?[.54,.52]:mode==='motion'?[.48,.46]:mode==='diff'?[.52,.46]:[.5,.85];
 setView(...view);if(mode==='steps')fit([...nodes.values()])
}
$('tree').onkeydown=e=>{if(e.key==='Escape')document.body.classList.remove('showL')};
$('filter').oninput=list;$('search').innerHTML=icon('search');
$('total').textContent=nodes.size;$('file').textContent=D.file;
$('hash').textContent=D.file+' · SHA-256 '+D.sha256;
$('toggleL').innerHTML=icon('menu')+' Состав';$('toggleL').onclick=()=>document.body.classList.toggle('showL');
$('reset').innerHTML=icon('reset')+' Сбросить';$('reset').onclick=()=>{move=D.start_motion??0;edges=true;outline.classList.add('on');filter='all';check=sorted[0];switchMode(D.start_motion!=null?'motion':D.library&&audit.gate==='pass'?'model':audit?'audit':'model')};
$('help').onclick=()=>$('guide').showModal();$('close').onclick=()=>$('guide').close();
$('show').onclick=()=>{hide.clear();pick=null;refresh(true)};
$('png').innerHTML=icon('image')+' Снимок PNG';
$('png').onclick=()=>{
 render();const c=document.createElement('canvas');c.width=canvas.width;c.height=canvas.height;
 const g=c.getContext('2d');g.fillStyle='#f1f5f4';g.fillRect(0,0,c.width,c.height);g.drawImage(canvas,0,0);g.drawImage($('label'),0,0);
 g.scale(px,px);g.fillStyle='#23343c';g.font='600 20px Segoe UI';g.fillText(D.title,20,32);
 g.font='13px Segoe UI';g.fillText($('subtitle').textContent,20,54);
 g.fillText(mode==='motion'?current().label+' · '+fmt(sample().q,5)+(current().motion.kind==='rotation'?'°':' мм'):mode==='diff'?D.diff.name+' · '+['A','B','Разница'][rev]:'КОНТУР     /     '+D.file,20,H-15);
 const link=document.createElement('a');link.download='kontur-'+mode+'.png';link.href=c.toDataURL();link.click()
};
for(const [id,title,enabled] of [['audit','Требования',audit],['model','Сборка',true],['motion','Движение',D.moves.length],['slice','Сечение',true],['diff','Редакции',D.diff],['steps','Этапы',D.steps.length]]){
 if(enabled)btn($('modes'),title,()=>switchMode(id),id).dataset.mode=id
}
const bar=$('tools');
btn(bar,'',()=>fit(),'fit','','Вписать модель');btn(bar,'',()=>zoom(1.25),'plus','','Приблизить');btn(bar,'',()=>zoom(.8),'minus','','Отдалить');
const ruler=btn(bar,'',()=>{dims=!dims;ruler.classList.toggle('on',dims);draw()},'rule','','Габариты видимых деталей');
const outline=btn(bar,'',()=>{edges=!edges;outline.classList.toggle('on',edges);sync()},'edges','on','Рёбра');
for(const [title,y,p] of [['Объём',.5,.85],['Спереди',0,0],['Сверху',0,1.5707],['Справа',Math.PI/2,0]]){
 const b=btn($('views'),title,()=>setView(y,p));Object.assign(b,{y,p})
}
document.title=D.title+' · Контур';
resize();move=D.start_motion??0;switchMode(D.start_motion!=null?'motion':D.library&&audit.gate==='pass'?'model':audit?'audit':'model');new ResizeObserver(resize).observe(stage);

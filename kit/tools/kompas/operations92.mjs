import {isWrite} from './response.mjs'
import {compatible,versionError} from './compat.mjs'
// 0.92.0. All CAD paths take the same checked adapter. Never acquire a session or retry.
import {randomUUID,createHash} from 'node:crypto'
import fs from 'node:fs'
import {join,isAbsolute} from 'node:path'
import * as old from '../kontur06.mjs'
import {allowedRoot} from './control06.mjs'

const uid=()=>({operation_id:randomUUID()})
const same=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-6
const positive=v=>Number.isFinite(v)&&v>0
const canonical=s=>String(s??'').replace(/\s/g,'')
const hash=file=>createHash('sha256').update(fs.readFileSync(file)).digest('hex')
function check(ok,message){
  if(!ok)throw Object.assign(Error(message),{code:'CHECK_FAILED'})
}
function one(items,label){
  check(items.length===1,label+' — совпадений '+items.length)
  return items[0]
}

// One entry per adapter invocation, including a request whose reply was lost.
function channel(invoke,warnings=[]){
  const calls=[]
  let stopped=false,active=false
  async function send(name,args){
    const fields=name==='kompas_run'?args.args:args
    const tool=name==='kompas_run'?args.id:name
    const write=isWrite(tool,fields)
    const safeRead=!write&&/^kompas_(operation_status$|session_status$|capabilities$|get_|list_|read_|measure)/.test(tool)
    check(!active&&(!stopped||safeRead),'Запись остановлена или вызов ещё выполняется')
    active=true
    const started=Date.now()
    const row={id:tool,operation_id:fields.operation_id??null,expected_revision:fields.expected_revision??null,
      revision_after:null,status:'pending',bytes:0,payload:0}
    calls.push(row)
    try{
      const raw=await invoke(name,args)
      const r=old.guard(raw,tool,fields)
      if(tool==='kompas_capabilities')check(compatible(r),versionError)
      row.bytes=Buffer.byteLength(JSON.stringify(raw))
      row.payload=Buffer.byteLength(JSON.stringify(r))
      row.response_status=row.status=r.status
      row.revision_after=r.revision_after??null
      if(r.warnings?.length)row.warnings=r.warnings
      for(const message of r.warnings??[])warnings.push({tool,message})
      return raw
    }catch(cause){
      stopped=true
      const e=cause instanceof Error?cause:Error(String(cause))
      e.tool=tool
      e.operation_id=fields.operation_id??e.operation_id??null
      e.expected_revision=fields.expected_revision??null
      if(!e.status||e.status==='succeeded')e.status=write?'outcome_unknown':'failed'
      e.code??=write?'TRANSPORT_UNKNOWN':'READ_FAILED'
      Object.assign(row,{status:e.status,code:e.code,partial_effects:e.partial_effects??null,retry_policy:e.retry_policy??null})
      row.response_status=e.response_status??null
      if(e.failed_step)row.failed_step=e.failed_step
      e.calls=calls.slice()
      throw e
    }finally{
      row.ms=Date.now()-started
      active=false
    }
  }
  return {send,calls,warnings}
}

export function checkedTransport(invoke,warnings=[]){
  const {send,calls}=channel(invoke,warnings)
  return Object.assign(async(name,args)=>old.guard(await send(name,args),name==='kompas_run'?args.id:name,name==='kompas_run'?args.args:args),{calls})
}

export async function client(invoke,app){
  const {send,calls}=channel(invoke)
  const c=await old.client(send,app)
  const op=async(...args)=>{
    const start=calls.length,prev=c.state.calls.length
    try{return await c.op(...args)}
    catch(e){
      if(calls.length>start && c.state.calls.length===prev)c.state.calls.push(calls.at(-1))
      throw e
    }
  }
  return {op,state:c.state,calls}
}

function service(link,document_id){
  const call=async(name,args)=>old.guard(await link.send('kompas_'+name,args)).result
  const context=async()=>{
    const r=await call('get_context',{document_id,detail:'minimal'})
    check(r.id===document_id&&r.kind==='part'&&r.unit_system==='mm'&&Number.isInteger(r.revision),'Контекст детали')
    return r
  }
  const run=(id,args={})=>call('run',{id:'kompas_'+id,args:{document_id,...args}})
  return {call,context,run}
}

async function readDepths(service){
  const list=await service.run('list_features')
  const rows=[]
  for(const f of list.filter(x=>['25','26'].includes(x.type))){
    const {parameters}=await service.run('list_feature_parameters',{feature_ref:f.feature_ref})
    for(const p of parameters.filter(x=>/^Расстояние [12]$/.test(x.parameter_note)&&positive(x.value)))
      rows.push({type:f.type,feature_ref:f.feature_ref,name:p.name,expression:p.expression,value:p.value})
  }
  return rows
}

export function selectDepth(rows,type,expression,value){
  check(['25','26'].includes(type)&&positive(value)&&canonical(expression),'Неверное задание глубины')
  const row=one(rows.filter(x=>x.type===type&&canonical(x.expression)===canonical(expression)),'Привязка '+expression)
  check(same(row.value,value),'Значение глубины '+expression)
  return row
}

async function inspect(link,id,expected){
  const service0=service(link,id)
  const {model}=await old.inspectPart(link.send,id,{...expected,depth:undefined})
  const depths={...expected.depths}
  if(expected.depth){
    check(!depths[expected.depth]||depths[expected.depth]==='25','Тип основания')
    depths[expected.depth]='25'
  }
  if(Object.keys(depths).length){
    const rows=await readDepths(service0)
    model.depths={}
    for(const [key,type] of Object.entries(depths)){
      const r=selectDepth(rows,type,key,model.parameters[key])
      model.depths[key]={type,variable:r.name,value:r.value,expression:r.expression}
    }
    if(expected.depth)model.depth=expected.depth
  }
  if(expected.expressions){
    const vars=await service0.run('list_variables')
    check(!vars.truncated,'Неполная таблица переменных')
    model.expressions={}
    for(const [key,expr] of Object.entries(expected.expressions)){
      const v=one(vars.variables.filter(x=>x.name===key),key)
      check(canonical(expr)&&canonical(v.expression)===canonical(expr)&&same(v.value,expected.parameters[key]),'Формула '+key)
      model.expressions[key]=v.expression
    }
  }
  check((await service0.context()).revision===model.revision,'Ревизия изменилась во время измерения')
  return model
}

export async function inspectPart(invoke,id,expected){
  const link=channel(invoke)
  return {model:await inspect(link,id,expected),warnings:link.warnings,calls:link.calls}
}

function extend(link,part){
  const document_id=part.documentId
  const {run,call}=service(link,document_id)
  const changed=async(id,fields,revision)=>{
    const r=await call('run',{id:'kompas_'+id,args:{...fields,expected_revision:revision,...uid()}})
    const next=await part.context()
    check(next.revision>revision,'Ревизия не выросла')
    return r
  }
  async function formula(name,expression,value){
    check(positive(value)&&typeof expression==='string'&&canonical(expression),'Проверьте формулу и ожидаемое значение')
    const rev=(await part.context()).revision
    const r=await changed('set_variable',{document_id,name,expression},rev)
    check(same(r.value_after,value),'Формула дала другое значение')
    return r.value_after
  }
  async function extrude(sketch,{operation,toward,depth,area,volume}){
    check(['cut','boss'].includes(operation)&&['+z','-z'].includes(toward)&&positive(area)&&positive(volume),'Проверьте операцию и объёмы')
    const rev=(await part.context()).revision,type=operation==='boss'?'25':'26'
    const vars=await run('list_variables')
    check(!vars.truncated,'Неполная таблица')
    const {value}=one(vars.variables.filter(v=>v.name===depth),depth)
    check(positive(value),'Глубина')
    const before=await readDepths({run})
    check(!before.some(x=>x.type===type&&canonical(x.expression)===depth),'Повтор привязки '+depth)
    const {sketch_ref}=one((await run('list_sketches')).rows.filter(s=>s.name===sketch&&s.created),sketch)
    const body=one(await run('list_bodies'),'Тело')
    check(body.kind==='solid','Нужно твёрдое тело')
    const r=await changed('extrude',{sketch_ref,operation,material_toward:toward,depth_mm:value,
      target_body_ref:body.body_ref,expected_volume_delta_mm3:area*value},rev)
    check(r.body_count===1 && (operation==='boss'?r.material_added_toward:r.material_removed_toward)?.replace('−','-')===toward &&
      Math.abs(r.volume_mm3-volume)<=volume*.0001,'Направление или объём')
    const bindRev=(await part.context()).revision
    const rows=await readDepths({run})
    const target=one(rows.filter(x=>x.type===type&&!x.expression&&same(x.value,value)&&
      !before.some(y=>y.name===x.name)),'Новая глубина')
    const result=await changed('bind_parameter',{document_id,feature_ref:target.feature_ref,
      parameter_name:target.name,expression:depth,expected_volume_mm3:volume},bindRev)
    check(result.rebuild_succeeded&&result.expression_read_back===depth&&same(result.value_after,value),'Привязка глубины')
    return selectDepth(await readDepths({run}),type,depth,value).value
  }
  let busy=false,stopped=false
  const methods={...part,formula,extrude,inspect:expected=>inspect(link,document_id,expected)}
  const out={documentId:document_id,calls:link.calls,warnings:link.warnings}
  for(const [name,fn] of Object.entries(methods))if(typeof fn==='function'){
    out[name]=async(...args)=>{
      check(!busy&&!stopped,'Объект остановлен или занят')
      busy=true
      const start=link.calls.length
      try{return await fn(...args)}
      catch(e){
        stopped=true
        const write=link.calls.slice(start).findLast(c=>c.operation_id)
        if(write&&!e.operation_id){
          e.operation_id=write.operation_id
          e.status='outcome_unknown'
          e.expected_revision=write.expected_revision
        }
        e.calls=link.calls.slice()
        throw e
      }finally{busy=false}
    }
  }
  return out
}

export async function newPart(invoke,app){
  const link=channel(invoke)
  return extend(link,await old.newPart(link.send,app))
}
export async function ownedPart(invoke,id){
  const link=channel(invoke)
  return extend(link,await old.ownedPart(link.send,id))
}
export async function drilledPlate(invoke,app,options){
  const link=channel(invoke)
  return extend(link,await old.drilledPlate(link.send,app,options))
}

export function compareModel(actual,expected){
  old.compareModel(actual,expected)
  for(const [name,type] of Object.entries(expected.depths??{})){
    const r=actual.depths?.[name]
    check(r?.type===type&&r.expression===name&&same(r.value,expected.parameters[name]),'Глубина '+name)
  }
  for(const [name,expr] of Object.entries(expected.expressions??{}))
    check(canonical(expr)&&canonical(actual.expressions?.[name])===canonical(expr),'Формула '+name)
  return actual
}

// Derived results come from the independent specification, never from evaluating CAD text in JS.
export function checkPlan(expected,steps){
  const formulas=expected.expressions??{}
  let prev=expected.parameters
  for(const {name,value,expected:next} of steps){
    check(positive(value)&&Object.hasOwn(prev,name)&&!Object.hasOwn(formulas,name),'Неуправляемая переменная '+name)
    check(next?.bounds?.length===6&&next.bounds.every(Number.isFinite)&&positive(next.volume),'Не задан контроль геометрии')
    check(next.parameters&&Object.keys(next.parameters).length===Object.keys(prev).length,'Состав таблицы')
    for(const [k,v] of Object.entries(prev)){
      const after=next.parameters[k]
      if(Object.hasOwn(formulas,k)){
        check(positive(after)&&canonical(next.expressions?.[k])===canonical(formulas[k]),'Потеря формулы '+k)
      }else check(same(after,k===name?value:v),'План '+k)
    }
    for(const [k,v] of Object.entries(expected.depths??{}))check(next.depths?.[k]===v,'Потеря привязки '+k)
    check(expected.depth===next.depth,'Смена основания')
    prev=next.parameters
  }
}

export async function prepareCopy(invoke,options){
  const {app,source,folder,expected,steps=[]}=options
  const link=channel(invoke)
  const extended=[expected,...steps.map(s=>s.expected)].some(x=>x?.expressions||x?.depths)
  if(!extended){
    const result=await old.prepareCopy(link.send,options)
    return {...result,calls:link.calls}
  }
  checkPlan(expected,steps)
  check(app&&isAbsolute(source)&&source.toLowerCase().endsWith('.m3d'),'Нужна исходная M3D')
  const {call}=service(link,null)
  const caps=await call('capabilities',{})
  const session=await call('session_status',{})
  check(session.this_host.owns_session&&!session.operations_needing_reconciliation&&
    !session.this_host.document_state_unknown&&!session.this_host.active_calls,'Нет свободного собственного сеанса')
  const root=allowedRoot(folder,caps.writable_roots)
  const dir=fs.mkdtempSync(join(root,'detail-'))
  const input=join(dir,'input.m3d'),changed=join(dir,'changed.m3d'),sourceHash=hash(source)
  let id=null,stage='copy'
  const completed=[]
  const open=async path=>{
    const doc=await call('open_document',{application_id:app,path,access:'edit',...uid()})
    check(doc.id&&doc.path===path&&doc.application_id===app,'Неверный документ')
    id=doc.id
  }
  const close=async()=>{
    const r=await call('close_document',{document_id:id,dirty_policy:'refuse',...uid()})
    check(r.closed,'Закрытие')
    id=null
  }
  try{
    fs.copyFileSync(source,input,fs.constants.COPYFILE_EXCL)
    check(hash(input)===sourceHash,'Хеш копии')
    await open(input)
    stage='inspect'
    const initial=await inspect(link,id,expected)
    let model=initial
    const {run}=service(link,id)
    for(const step of steps){
      stage='set_variable:'+step.name
      const r=await run('set_variable',{name:step.name,value:step.value,expected_revision:model.revision,...uid()})
      model=await inspect(link,id,step.expected)
      check(model.revision===r.revision_after,'Неверная ревизия после перестроения')
      completed.push({name:step.name,value:step.value,model})
    }
    stage='save'
    const saved=await run('save_document',{expected_revision:model.revision,target_path:changed,...uid()})
    check(saved.path===changed&&saved.file_kind==='Part'&&hash(changed)===saved.sha256?.toLowerCase(),'Не подтверждён файл')
    await close()
    // Reuse the versioned export pipeline. Its native.json describes the final export only.
    stage='export'
    const target=steps.at(-1)?.expected??expected
    const exported=await old.prepareCopy(link.send,{...options,folder:dir,source:changed,steps:[],
      expected:{...target,depth:undefined}})
    stage='reopen'
    const part=join(exported.dir,'part.m3d')
    await open(part)
    const reopened=await inspect(link,id,target)
    await close()
    check(hash(part)===exported.report.files.m3d.sha256&&hash(changed)===exported.report.sourceHash&&
      hash(input)===sourceHash&&hash(source)===sourceHash,'Изменён файл')
    const checks={sourceHash,initial,completed,reopened}
    fs.writeFileSync(join(exported.dir,'bindings.json'),JSON.stringify(checks,null,2),{flag:'wx'})
    return {...exported,checks,calls:link.calls}
  }catch(e){
    e.calls=link.calls.slice()
    e.details??={stage,dir,completed,...await old.reconcile(invoke,id,e)}
    throw e
  }
}

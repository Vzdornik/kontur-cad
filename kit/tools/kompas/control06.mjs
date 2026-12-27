import {compatible,versionError,supported} from './compat.mjs'
// Read-only reconciliation. No retries, resets, or ownership transfers.
import {randomUUID,createHash} from 'node:crypto'
import fs from 'node:fs'
import {join,relative,isAbsolute,sep} from 'node:path'
import {guard} from './client03.mjs'
import {checkLayout} from './part05.mjs'

const uuid=()=>({operation_id:randomUUID()})
function ensure(value,message){
  if(!value)throw Object.assign(Error(message),{code:'CHECK_FAILED'})
}
const sha=file=>createHash('sha256').update(fs.readFileSync(file)).digest('hex')
const close=(a,b,tol)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=tol
const pending=new Set(['queued','running','outcome_unknown'])

export async function reconcile(invoke,documentId,failure){
  const read=async(name,args)=>guard(await invoke('kompas_'+name,args)).result
  const info={documentId,operation_id:failure.operation_id??null,status:failure.status??null,
    partial_effects:failure.partial_effects??null,retry_policy:failure.retry_policy??null,
    code:failure.code??'LOCAL',action:'stop'}
  try{
    const session=await read('session_status',{})
    info.owned=session.this_host.owns_session
    if(!info.owned)return info
    if(info.operation_id && (pending.has(info.status)||info.status==null||info.partial_effects)){
      const r=await read('run',{id:'kompas_operation_status',args:{operation_id:info.operation_id}})
      info.observed=r.status
      info.partial_effects=r.error?.partial_effects??r.partial_effects??info.partial_effects
      if(!['succeeded','failed','cancelled'].includes(r.status)||r.needs_reconciliation)return info
    }
    if(session.operations_needing_reconciliation||session.this_host.document_state_unknown||
      session.this_host.active_calls||(!info.operation_id&&pending.has(info.status)))return info
    if(documentId){
      const ctx=await read('get_context',{detail:'minimal',document_id:documentId})
      info.context={revision:ctx.revision,features:ctx.feature_count,bodies:ctx.body_count,dirty:ctx.dirty}
    }
  }catch(e){info.read_error=e.code??e.message}
  return info
}

export function checkedTransport(invoke,warnings=[]){
  return async(name,args)=>{
    const fields=name==='kompas_run'?args.args:args
    const tool=name==='kompas_run'?args.id:name
    try{
      const raw=await invoke(name,args)
      const r=guard(raw,tool,fields)
      if(tool==='kompas_capabilities')ensure(compatible(r),versionError)
      for(const message of r.warnings??[])warnings.push({tool,message})
      return r
    }catch(error){
      error.tool=tool
      error.operation_id??=fields.operation_id
      if(!error.status && error.operation_id){
        error.status='outcome_unknown'
        error.code??='TRANSPORT_UNKNOWN'
      }
      throw error
    }
  }
}

// Plan a transition for a rectangular plate with fixed centres. Reducing the
// diameter first and increasing it last keeps every intermediate state valid.
export function planPlate(initial,target,centers,origin=[0,0]){
  const keys=['LengthX','WidthY','HeightZ','BoreDia']
  const state={...initial}, steps=[]
  function validate(v){
    ensure(Object.keys(v).length===4&&keys.every(k=>Number.isFinite(v[k])&&v[k]>0),'Нужны четыре положительных размера')
    checkLayout(origin,v.LengthX,v.WidthY,centers,v.BoreDia)
  }
  validate(initial)
  validate(target)
  const order=['LengthX','WidthY','HeightZ']
  if(target.BoreDia<initial.BoreDia)order.unshift('BoreDia')
  else order.push('BoreDia')
  for(const name of order){
    if(state[name]===target[name])continue
    state[name]=target[name]
    validate(state)
    steps.push({name,value:state[name],parameters:{...state}})
  }
  return steps
}

export function compareModel(actual,expected){
  ensure(actual.bodies===1 && actual.solid===true,'Нужно одно твёрдое тело')
  ensure(expected.bounds?.length===6 && actual.bounds?.length===6 &&
    expected.bounds.every((v,i)=>close(v,actual.bounds[i],.01)),'Габариты вне допуска 0,01 мм')
  ensure(expected.volume>0 && close(actual.volume,expected.volume,expected.volume*.0001),'Объём вне допуска 0,01%')
  for(const [k,v] of Object.entries(expected.parameters??{}))
    ensure(close(v,actual.parameters[k],1e-6),'Переменная '+k)
  if(expected.types)ensure(JSON.stringify(actual.types)===JSON.stringify(expected.types),'Состав дерева')
  if(expected.sketchCount!=null)ensure(actual.sketchCount===expected.sketchCount,'Число эскизов')
  for(const name of expected.defined??[])ensure(actual.defined[name]===true,'Определённость '+name)
  for(const [k,v] of Object.entries(expected.dimensions??{}))ensure(actual.dimensions[k]===v,'Связь '+k)
  if(expected.depth)ensure(actual.depth===expected.depth,'Связь глубины')
  return actual
}

function api(invoke,warnings){
  const call=checkedTransport(invoke,warnings)
  return {
    direct:async(op,args={})=>(await call('kompas_'+op,args)).result,
    run:async(op,args)=>(await call('kompas_run',{id:'kompas_'+op,args})).result,
  }
}

async function preflight(direct){
  const s=await direct('session_status')
  ensure(s.this_host.owns_session && !s.operations_needing_reconciliation &&
         !s.this_host.document_state_unknown,'Нужен собственный сеанс с известным состоянием')
  const caps=await direct('capabilities')
  ensure(supported(caps.server_version),versionError)
  return caps
}

async function inspect({direct,run},document_id,expected){
  const doc={document_id}, read=(id,fields={})=>run(id,{...doc,...fields})
  const ctx=await direct('get_context',{...doc,detail:'minimal'})
  ensure(ctx.id===document_id && ctx.kind==='part' && ctx.unit_system==='mm' &&
    Number.isInteger(ctx.revision),'Контекст детали')
  const vars=await read('list_variables')
  ensure(!vars.truncated,'Неполная таблица переменных')
  const parameters=Object.fromEntries(vars.variables.map(v=>[v.name,v.value]))
  const features=await read('list_features')
  ensure(features.length===ctx.feature_count && features.every(f=>f.state),'Неактивный элемент дерева')
  const sketches=(await read('list_sketches')).rows
  const defined={},dimensions={}
  for(const name of expected.defined??[]){
    const found=sketches.filter(s=>s.name===name)
    ensure(found.length===1 && found[0].created,'Эскиз '+name)
    const sketch_ref=found[0].sketch_ref
    // Entering a sketch can refresh its previously stale definition state.
    const {objects}=await run('list_sketch_constraints',{sketch_ref})
    for(const c of objects.flatMap(o=>o.constraints)){
      ensure(c.valid,'Недействительная связь '+name)
      if(c.type==='ksCDimWithVariable' && c.variable){
        ensure(!Object.hasOwn(dimensions,c.variable),'Неоднозначная связь '+c.variable)
        dimensions[c.variable]=c.expression
        if(Object.hasOwn(expected.dimensions??{},c.variable))
          ensure(close(c.value,parameters[c.expression],1e-6),'Значение связи '+c.variable)
      }
    }
    defined[name]=(await run('get_sketch_status',{sketch_ref})).is_fully_defined
  }
  let depth
  if(expected.depth){
    const bases=features.filter(f=>f.type==='25')
    ensure(bases.length===1,'Неоднозначное основание')
    const p=await read('list_feature_parameters',{feature_ref:bases[0].feature_ref})
    const matches=p.parameters.filter(x=>x.expression===expected.depth &&
      close(x.value,parameters[expected.depth],1e-6) && /^Расстояние [12]$/.test(x.parameter_note))
    ensure(matches.length===1,'Глубина основания')
    depth=matches[0].expression
  }
  const b=await read('list_bodies')
  ensure(b.length===1 && ctx.body_count===1 && b[0].kind==='solid','Нужно одно твёрдое тело')
  const m=await run('measure',{target_ref:b[0].body_ref,properties:['bbox','volume']})
  return compareModel({revision:ctx.revision,parameters,bodies:b.length,solid:true,
    types:features.map(f=>f.type).sort(),sketchCount:sketches.length,defined,dimensions,depth,
    bounds:[...m.bbox.min_mm,...m.bbox.max_mm],volume:m.volume_mm3},expected)
}

export async function inspectPart(invoke,documentId,expected){
  const warnings=[], service=api(invoke,warnings)
  await preflight(service.direct)
  const model=await inspect(service,documentId,expected)
  return {model,warnings}
}

export function allowedRoot(folder,roots){
  const real=fs.realpathSync(folder)
  ensure(roots.some(root=>{
    if(!isAbsolute(root)||!fs.existsSync(root))return false
    const rel=relative(fs.realpathSync(root),real)
    return !isAbsolute(rel)&&rel!=='..'&&!rel.startsWith('..'+sep)
  }),'Путь вне разрешённых корней MCP')
  return real
}

function verifyFile(path,declared){
  const size=fs.statSync(path).size, sha256=sha(path)
  ensure(size>0 && size===(declared.bytes??declared.byte_length),'Размер '+path)
  if(declared.sha256)ensure(sha256===declared.sha256.toLowerCase(),'SHA-256 '+path)
  return {size,sha256}
}

// Every call uses a unique staging directory. Never overwrite or close an existing user file.
export async function prepareCopy(invoke,{app,source,folder,expected,steps=[],stl=false}){
  let stage='preflight',documentId=null,dir
  const warnings=[], service=api(invoke,warnings),{direct,run}=service
  const completed=[]
  try{
    ensure(app && isAbsolute(source) && source.toLowerCase().endsWith('.m3d'),'Путь к исходной детали')
    const caps=await preflight(direct)
    const root=allowedRoot(folder,caps.writable_roots)
    const sourceHash=sha(source)
    dir=fs.mkdtempSync(join(root,'kontur-'))
    const path=join(dir,'input.m3d'),part=join(dir,'part.m3d')
    fs.copyFileSync(source,path,fs.constants.COPYFILE_EXCL)
    ensure(sourceHash===sha(path),'Исходник изменился')
    const open=async file=>{
      const r=await direct('open_document',{application_id:app,path:file,access:'edit',...uuid()})
      ensure(r.id && r.path===file && r.application_id===app,'Открыт другой документ')
      documentId=r.id
    }
    const closeFile=async()=>{
      const r=await direct('close_document',{document_id:documentId,dirty_policy:'refuse',...uuid()})
      ensure(r.closed,'Закрытие не подтверждено')
      documentId=null
    }
    stage='open'
    await open(path)
    stage='inspect'
    let model=await inspect(service,documentId,expected)
    const initial=model
    const next={...model.parameters}
    for(const step of steps){
      ensure(Object.hasOwn(next,step.name) && Number.isFinite(step.value) && step.value>0,'Неверный размер '+step.name)
      next[step.name]=step.value
      for(const [k,v] of Object.entries(next))ensure(close(step.expected?.parameters?.[k],v,1e-6),'План '+k)
      ensure(step.expected.bounds?.length===6 && step.expected.bounds.every(Number.isFinite) &&
        Number.isFinite(step.expected.volume)&&step.expected.volume>0,'Не задана проверка шага')
    }
    for(const step of steps){
      stage='set_variable:'+step.name
      const result=await run('set_variable',{document_id:documentId,expected_revision:model.revision,
        name:step.name,value:step.value,...uuid()})
      ensure(result.read_back_verified && result.rebuild_result && result.revision_after>model.revision &&
        close(result.value_after,step.value,1e-6),'Изменение не подтверждено')
      stage='inspect:'+step.name
      model=await inspect(service,documentId,step.expected)
      completed.push({name:step.name,value:step.value,volume:model.volume,revision:model.revision})
    }
    stage='save'
    const saved=await run('save_document',{document_id:documentId,expected_revision:model.revision,target_path:part,...uuid()})
    ensure(saved.file_kind==='Part' && saved.path===part,'Не подтверждён формат M3D')
    const files={m3d:verifyFile(part,saved)}
    stage='reopen'
    await closeFile()
    await open(part)
    const reopened=await inspect(service,documentId,steps.at(-1)?.expected??expected)
    ensure(close(reopened.volume,model.volume,model.volume*.0001),'Объём изменился при открытии')
    const current=async()=>{
      const ctx=await direct('get_context',{document_id:documentId,detail:'minimal'})
      ensure(ctx.path===part && !ctx.dirty && ctx.revision===reopened.revision,'Документ изменён')
      return {document_id:documentId,expected_revision:ctx.revision,...uuid()}
    }
    stage='step'
    const output_path=join(dir,'part.step')
    const step=await run('export_step',{...await current(),output_path})
    ensure(step.output_path===output_path && step.units==='mm' && step.unique_solids===1,'Структура STEP')
    files.step=verifyFile(output_path,step)
    if(stl){
      stage='stl'
      const target_path=join(dir,'part.stl')
      const mesh=await run('export_stl',{...await current(),target_path,binary:true,max_edge_length_mm:3,normal_angle_deg:5})
      ensure(mesh.target_path===target_path && mesh.triangle_count>0 && mesh.format_binary_written,'Структура STL')
      files.stl={...verifyFile(target_path,mesh),triangles:mesh.triangle_count,maxEdge:mesh.mesh_step_mm}
    }
    stage='close'
    await closeFile()
    ensure(sha(part)===files.m3d.sha256 && sha(source)===sourceHash && sha(path)===sourceHash,'Файл изменился')
    const report={stage:'awaiting_independent_check',sourceHash,initial,completed,reopened,files,warnings}
    fs.writeFileSync(join(dir,'native.json'),JSON.stringify(report,null,2),{flag:'wx'})
    return {dir,report}
  }catch(error){
    error.details={stage,dir,completed,warnings,...await reconcile(invoke,documentId,error)}
    throw error
  }
}

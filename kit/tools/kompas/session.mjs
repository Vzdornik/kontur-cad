// КОМПАС MCP. Клиент владеет сеансом, путь указывает на расходную копию.
// invoke(name, args) -> CallToolResult. При отказе остановиться и сверить состояние.
import {guard} from './response.mjs'
const reads = /^(get_|list_|read_|measure$|operation_status$)/
const direct = new Set(['open_document','get_context','close_document'])
const noRevision = new Set(['open_document','close_document','rebuild','run_scenario'])
const sketchLocal = new Set(['delete_sketch_constraint','list_sketch_entities','list_sketch_constraints',
 'get_sketch_status','create_sketch_constraint','create_sketch_dimension','measure'])

function session(invoke, applicationId, uuid = () => globalThis.crypto.randomUUID()) {
 let stopped=false
 const state = {doc:null, rev:null, calls:[]}
 async function op(id, args={}) {
  if(id!=='open_document' && !state.doc) throw Error('Нет открытого документа')
  if(id==='open_document' && state.doc) throw Error('Сначала закройте текущую деталь')
  if(stopped&&!reads.test(id))throw Error('Запись остановлена. Сверьте состояние.')
  const input={...args}
  if(id==='open_document') input.application_id=applicationId
  else if(id!=='operation_status'&&!sketchLocal.has(id)) input.document_id=state.doc
  if(!reads.test(id)){
   input.operation_id=uuid()
   if(!noRevision.has(id)) {
    if(!Number.isInteger(state.rev)) throw Error('Требуется get_context')
    input.expected_revision=state.rev
   }
  }
  const name='kompas_'+id, start=Date.now()
  let raw,r
  try{
   raw=await (direct.has(id)?invoke(name,input):invoke('kompas_run',{id:name,args:input}))
   r=guard(raw,name,input)
  }catch(error){
   state.rev=null
   stopped=true
   state.calls.push({id,status:error?.status==='succeeded'?'failed':error?.status??'unknown',
    code:error?.code,failed_step:error?.failed_step,operation_id:input.operation_id??null,
    partial_effects:error?.partial_effects??null,retry_policy:error?.retry_policy??null,ms:Date.now()-start})
   throw error
  }
  const size=x=>encodeURIComponent(JSON.stringify(x)).replace(/%../g,'x').length
  const reports=id==='run_scenario'?[r,r.result,...r.result.steps]:[r]
  const warnings=reports.flatMap(v=>v.warnings??[])
  state.calls.push({id,ms:Date.now()-start,bytes:size(raw),payload:size(r),status:r.status,
   ...(warnings.length?{warnings}:{})})
  if(id==='operation_status')return r.result
  if(r.document_id) state.doc=r.document_id
  if(r.revision_after!=null) state.rev=r.revision_after
  if(id==='run_scenario') state.rev=null // Сценарий не выдаёт общую ревизию.
  if(id==='close_document') {state.doc=null; state.rev=null}
  return r.result
 }
 return {op,state}
}

async function batchSize(op,name,value,rev){
 const steps=[
  {step_id:'set',tool:'kompas_set_variable',arguments:{name,value,expected_revision:rev}},
  {step_id:'regen',tool:'kompas_rebuild',arguments:{}},
  {step_id:'bodies',tool:'kompas_list_bodies',arguments:{}}
 ]
 return op('run_scenario',{scenario_version:1,checkpoint_policy:'none',on_error:'stop',steps})
}

async function resize(client,name,value,batched=true){
 const {op,state}=client
 if(!Number.isFinite(value)||!Number.isInteger(state.rev)) throw Error('Значение или ревизия')
 let set, bodies
 if(batched){
  const r=await batchSize(op,name,value,state.rev)
  if(r.status!=='succeeded'||r.steps.length!==3||r.steps.some(s=>s.status!=='succeeded'))
   throw Error('Прерван сценарий '+r.failed_step)
  set=r.steps[0].result
  bodies=r.steps[2].result
 }else{
  set=await op('set_variable',{name,value})
  await op('rebuild')
  bodies=await op('list_bodies')
 }
 if(!set.read_back_verified||set.name!==name||!(Math.abs(set.value_after-value)<1e-6))
  throw Error('Ошибка чтения '+name)
 await op('get_context',{detail:'minimal'})
 return bodies
}

async function saveOpen(op,path,access='edit'){
 await op('get_context',{detail:'minimal'})
 const saved=await op('save_document',{target_path:path})
 await op('close_document',{dirty_policy:'refuse'})
 await op('open_document',{path,access})
 await op('get_context',{detail:'minimal'})
 return saved.sha256
}

async function leanResize(client,name,value) {
 const previous=client.state.rev
 if(!Number.isFinite(value)||!Number.isInteger(previous))throw Error('Размер или ревизия')
 const set=await client.op('set_variable',{name,value})
 if(!set.read_back_verified||set.name!==name||!(Math.abs(set.value_after-value)<1e-6)||
    !set.rebuild_result||!Number.isInteger(client.state.rev)||client.state.rev<=previous){
  client.state.rev=null
  throw Error('Нет подтверждения изменения и перестроения '+name)
 }
 return client.op('list_bodies')
}

async function slimBatch(client,name,value){
 const {op,state}=client
 if(!Number.isFinite(value)||!Number.isInteger(state.rev))throw Error('Размер или ревизия')
 const previous=state.rev
 const run=await op('run_scenario',{scenario_version:1,checkpoint_policy:'none',on_error:'stop',steps:[
  {step_id:'set',tool:'kompas_set_variable',arguments:{name,value,expected_revision:previous}},
  {step_id:'bodies',tool:'kompas_list_bodies',arguments:{}}
 ]})
 const [step,read]=run.steps
 const set=step?.result
 if(run.status!=='succeeded'||run.steps.length!==2||step.status!=='succeeded'||
    read.status!=='succeeded'||step.step_id!=='set'||read.step_id!=='bodies'||
    !set?.read_back_verified||!set.rebuild_result||set.name!==name||!(Math.abs(set.value_after-value)<1e-6)||
    !Number.isInteger(step.revision_after)||step.revision_after<=previous||
    set.revision!==step.revision_after||run.document_id_after!==state.doc)
  throw Error('Нет подтверждения изменения или ревизии для '+name)
 // Единственная мутация — set. Второй шаг только читает полученную ревизию.
 state.rev=step.revision_after
 return read.result
}

function summary(calls,fields){
 const warnings=[...new Set(calls.flatMap(c=>c.warnings??[]))]
 const sum=k=>calls.reduce((s,c)=>s+c[k],0)
 if(!calls.length||calls.some(c=>c.status!=='succeeded'||c.failed?.length))throw Error('Есть непроверенная операция')
 const message=JSON.stringify({...fields,...(warnings.length?{warnings:warnings.length,first:(typeof warnings[0]==='string'?warnings[0]:JSON.stringify(warnings[0])).slice(0,120)}:{})})
 return {message,calls:calls.length,ms:sum('ms'),raw:sum('bytes'),payload:sum('payload'),
  sent:encodeURIComponent(message).replace(/%../g,'x').length,warnings}
}

export {session,resize,saveOpen,leanResize,slimBatch,summary}

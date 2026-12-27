// Versioned boundaries. A CallToolResult includes its structured payload.
import fs from 'node:fs'
import {validateReply,failureStatus,isWrite} from './response.mjs'
import {join} from 'node:path'
import {createHash} from 'node:crypto'
import {performance} from 'node:perf_hooks'

export const meterVersion='0.95.1'
const bytes=x=>Buffer.byteLength(JSON.stringify(x),'utf8')
const sum=(rows,k)=>rows.reduce((n,r)=>n+r[k],0)
const check=(v,s)=>{if(!v)throw Error(s)}

function outcome(r,toolError,op,fields){
  const info={response_status:r?.status??null,warnings:r?.warnings??[]}
  try{
    validateReply(r,op,fields,toolError)
    return {...info,status:'succeeded',code:null,partial_effects:null,retry_policy:null}
  }catch(error){
    return {...info,status:failureStatus(error,isWrite(op,fields)),code:error?.code??'INVALID_RESPONSE',
      failed_step:error?.failed_step,step_code:error?.step_code,partial_effects:error?.partial_effects??null,
      retry_policy:error?.retry_policy??null}
  }
}

// No retries here. A caller that deliberately retries must identify the original attempt.
export function measureInvoke(invoke,{phase=()=>'work',record=()=>{}}={}){
  const rows=[]
  async function send(name,args,{retryOf=null}={}){
    const op=name==='kompas_run'?args.id:name,fields=name==='kompas_run'?args.args:args
    const prior=retryOf===null?null:rows[retryOf-1]
    check(retryOf===null||(Number.isInteger(retryOf)&&prior?.op===op&&prior.status!=='pending'),'Invalid retry reference')
    const row={n:rows.length+1,phase:phase(),op,retryOf,operation_id:fields.operation_id??null,
      expected_revision:fields.expected_revision??null,request_bytes:bytes({name,arguments:args}),
      result_bytes:0,payload_bytes:0,status:'pending',warnings:[],rescued:0}
    rows.push(row)
    const start=performance.now()
    try{
      const raw=await invoke(name,args)
      row.ms=performance.now()-start
      row.result_bytes=bytes(raw)
      const r=raw.structuredContent??JSON.parse(raw.content[0].text)
      row.payload_bytes=bytes(r)
      Object.assign(row,outcome(r,raw.isError,op,fields))
      if(op==='kompas_disconnect')row.rescued=r.result?.owned_instance_shutdown?.rescue_copies?.length??0
      return raw
    }catch(error){
      row.ms??=performance.now()-start
      row.status=failureStatus(error,isWrite(op,fields))
      row.response_status=error?.response_status??null
      row.failed_step=error?.failed_step
      row.step_code=error?.step_code
      row.code=error?.code??(row.result_bytes?'INVALID_RESPONSE':'TRANSPORT_ERROR')
      row.partial_effects=error?.partial_effects??null
      row.retry_policy=error?.retry_policy??null
      throw error
    }finally{
      record(row)
    }
  }
  return Object.assign(send,{rows})
}

export function totals(rows){
  check(rows.every(r=>r.status!=='pending'),'Calls still in progress')
  const legacy=rows.some(r=>r.legacy)
  const errors=rows.filter(r=>r.status!=='succeeded')
  return {calls:rows.length,retries:legacy?null:rows.filter(r=>r.retryOf!=null).length,
    failures:errors.length,unknown:errors.filter(r=>['unknown','outcome_unknown'].includes(r.status)).length,
    warnings:sum(rows.map(r=>({n:r.warnings.length})),'n'),rescued:sum(rows,'rescued'),
    request_bytes:sum(rows,'request_bytes'),result_bytes:legacy?null:sum(rows,'result_bytes'),
    payload_bytes:sum(rows,'payload_bytes'),invoke_ms:legacy?null:sum(rows,'ms'),
    missing_results:legacy?null:rows.filter(r=>!r.result_bytes).length}
}

export function brief(rows,result){
  const notes=rows.filter(r=>r.status!=='succeeded'||r.warnings.length).map(r=>({
    n:r.n,op:r.op,status:r.status,response_status:r.response_status,failed_step:r.failed_step,step_code:r.step_code,code:r.code,warnings:r.warnings,operation_id:r.operation_id,
    expected_revision:r.expected_revision,partial_effects:r.partial_effects,retry_policy:r.retry_policy
  }))
  const t=totals(rows)
  return {accepted:result?.accepted===true&&t.calls>0&&!t.failures,calls:t.calls,retries:t.retries,
    errors:t.failures,notes,result}
}

export function codeInventory(root,files){
  check(new Set(files).size===files.length,'Repeated file')
  return files.map(file=>{
    const data=fs.readFileSync(join(root,file),'utf8').replaceAll('\r\n','\n')
    return {file,bytes:Buffer.byteLength(data),sha256:createHash('sha256').update(data).digest('hex')}
  })
}

// Historical traces only contain {op,fields,r}. Keep the original request convention.
export function replayMetrics({root,sessions,codeRoot,files}){
  check(sessions.length>0&&new Set(sessions).size===sessions.length,'Empty or repeated session')
  const records=sessions.map(id=>{
    const lines=fs.readFileSync(join(root,id,'trace.jsonl'),'utf8').trim().split(/\r?\n/)
    const rows=lines.map((s,i)=>{
      const {op,fields,r}=JSON.parse(s)
      check(op&&fields&&r?.status,'Invalid trace row')
      return {legacy:true,n:i+1,op,...outcome(r,false,op,fields),request_bytes:bytes({op,fields}),payload_bytes:bytes(r),
        rescued:op==='kompas_disconnect'?r.result?.owned_instance_shutdown?.rescue_copies?.length??0:0}
    })
    return {id,rows}
  })
  const code=codeInventory(codeRoot,files)
  return {version:meterVersion,request_format:'op + fields',code,script_bytes:sum(code,'bytes'),
    totals:totals(records.flatMap(r=>r.rows)),records:records.map(({id,rows})=>({id,...totals(rows),
      errors:rows.filter(r=>r.status!=='succeeded').map(({n,op,status,code})=>({n,op,status,code}))}))}
}

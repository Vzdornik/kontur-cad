import {compatible} from './kompas/compat.mjs'
export * from './kontur96.mjs'
export const version='0.98.0'
import {newPart,ownedPart,inspectOnce,guard} from './kontur96.mjs'

const check=(ok,code)=>{if(!ok)throw Object.assign(Error(code),{code})}

// One private, serial MCP connection. Only these pinned part methods may use
// the version check. Never expose a cached capabilities response to callers.
export function partSession(invoke){
  check(typeof invoke==='function','INVOKE_REQUIRED')
  let host,owner,versionCheck,active,closed=false,previous
  let sent=0
  const hits={}
  const stats=()=>({sent,reused:{...hits}})
  const close=()=>{
    closed=true
    previous=versionCheck=undefined
  }
  const reuse=(op,raw)=>{
    hits[op]=(hits[op]??0)+1
    return raw
  }
  async function send(name,args){
    check(active&&!closed,'SESSION_CLOSED')
    const op=name==='kompas_run'?args.id:name
    if(name==='kompas_capabilities'&&versionCheck&&owner)
      return reuse(op,versionCheck)

    // One entry, one public method. Writes, unrelated reads and errors
    // invalidate it. Never reuse either boundary of a model inspection.
    const last=previous
    previous=undefined
    const eligible=(active==='extrude'&&op==='kompas_get_context')||
      (active==='rectangle'&&op==='kompas_list_variables')||
      (['rectangle','circles'].includes(active)&&op==='kompas_list_sketches')
    const key=eligible?JSON.stringify([name,args]):null
    if(last&&key===last.key)return reuse(op,last.raw)
    sent++
    const raw=await invoke(name,args)
    const r=guard(raw,op,name==='kompas_run'?args.args:args),v=r.result
    if(name==='kompas_capabilities'||name==='kompas_session_status'){
      // The connected 0.21.1 capabilities response omits host_pid. Status
      // always supplies it, and every preflight must pass status before use.
      if(name==='kompas_session_status'||v.host_pid!=null){
        check(Number.isSafeInteger(v.host_pid)&&v.host_pid>0,'HOST_PID')
        host??=v.host_pid
        check(v.host_pid===host,'HOST_CHANGED')
      }
      if(name==='kompas_capabilities'){
        check(compatible(r),'MCP_VERSION')
        // Legacy methods only consume contract_version and server_version.
        // Never replay session state, writable roots, diagnostics or tools.
        if(!r.warnings?.length)versionCheck={structuredContent:{status:r.status,
          contract_version:r.contract_version,result:{server_version:v.server_version}}}
      }else{
        const h=v.this_host
        check(h?.owns_session&&h.generation&&!h.document_state_unknown&&!h.releasing&&
          h.active_calls===0&&v.operations_needing_reconciliation===0,'SESSION_UNSAFE')
        const identity=JSON.stringify([h.generation,h.worker_pid,h.worker_restarts])
        owner??=identity
        check(owner===identity,'OWNER_CHANGED')
      }
    }
    const doc=r.document_id,rev=r.revision_after
    if(!r.warnings?.length&&doc&&Number.isSafeInteger(rev)&&rev===v?.revision){
      if(eligible&&doc===(name==='kompas_run'?args.args:args).document_id&&
        doc===(op==='kompas_get_context'?v.id:v.document_id)&&!v.truncated)
        previous={raw,key,doc,rev}
      // The first sketch lookup is followed by an entity read, then by the
      // identical lookup for the first constraint. Both replies must agree.
      if(op==='kompas_list_sketch_entities'&&last&&doc===last.doc&&v.document_id===doc&&rev===last.rev)
        previous=last
    }
    return raw
  }
  async function call(method,fn){
    check(!closed,'SESSION_CLOSED')
    check(!active,'SESSION_BUSY')
    active=method
    try{return await fn()}
    catch(e){close();throw e}
    finally{active=previous=undefined}
  }
  function bind(p){
    // Underlying .calls include local lookups. Report physical traffic only
    // through stats() and the caller's meter below the scope.
    const result={documentId:p.documentId,warnings:p.warnings}
    for(const [name,fn] of Object.entries(p))if(typeof fn==='function')
      result[name]=(...args)=>call(name,()=>fn(...args))
    return result
  }
  return {
    newPart:app=>call('newPart',async()=>bind(await newPart(send,app))),
    ownedPart:id=>call('ownedPart',async()=>bind(await ownedPart(send,id))),
    inspectOnce:(id,expected)=>call('inspectOnce',async()=>{
      const {model,warnings}=await inspectOnce(send,id,expected)
      return {model,warnings}
    }),
    stats,close
  }
}

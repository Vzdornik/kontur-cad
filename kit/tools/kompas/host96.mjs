import {compatible,supported} from './compat.mjs'
// Explicit, private stdio host. No attachment to existing CAD and no forced takeover.
import fs from 'node:fs'
import {fileURLToPath} from 'node:url'
import {join,isAbsolute} from 'node:path'
import {homedir} from 'node:os'
import {randomUUID} from 'node:crypto'
import {spawn,execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {guard} from './client03.mjs'
import {allowedRoot} from './control06.mjs'

const uid=()=>({operation_id:randomUUID()})
const fail=(code,message)=>Object.assign(Error(message),{code})
const ensure=(ok,code)=>{if(!ok)throw fail(code,code)}
const read=p=>JSON.parse(fs.readFileSync(p,'utf8').replace(/^\uFEFF/,''))
const validMs=n=>Number.isSafeInteger(n)&&n>0&&n<=2147483647
function absolute(path){
  ensure(typeof path==='string'&&isAbsolute(path),'ABSOLUTE_PATH_REQUIRED')
  return fs.realpathSync(path)
}

export function hostPaths(options={}){
  const selected=options.home??process.env.KONTUR_MCP_HOME
  const local=v=>fileURLToPath(new URL('../../.mcp-'+v,import.meta.url))
  const bundledVersion=selected==null?['0.25.0','0.24.0'].find(v=>fs.existsSync(local(v))):undefined
  const bundled=bundledVersion!==undefined
  const home=absolute(selected??(bundled?local(bundledVersion):join(homedir(),'AppData/Local/KompasMCP')))
  const host=absolute(options.host??(bundled?undefined:process.env.KONTUR_MCP_HOST)??join(home,'current/KompasMcp.Host.exe'))
  const config=absolute(options.config??(bundled?undefined:process.env.KONTUR_MCP_CONFIG)??join(home,'config/kompas-mcp.json'))
  const cfg=read(config)
  ensure(fs.statSync(host).isFile()&&cfg.writable_roots?.length&&cfg.export_roots?.length,'HOST_CONFIG')
  const roots=cfg.writable_roots.map(absolute),exports=cfg.export_roots.map(absolute)
  ensure([...roots,...exports].every(p=>fs.statSync(p).isDirectory()),'MCP_ROOT')
  const folder=allowedRoot(absolute(options.folder??(bundled?undefined:process.env.KONTUR_SANDBOX)??roots[0]),roots)
  ensure(fs.statSync(folder).isDirectory(),'NOT_DIRECTORY')
  return {host,config,folder,roots,exports,bundled,bundledVersion}
}

// One outstanding request. A late reply cannot be consumed by the next request.
export function boundedInvoke(invoke,timeoutMs=120000){
  ensure(validMs(timeoutMs),'INVALID_TIMEOUT')
  let stopped=false,active=false
  async function send(name,args={}){
    ensure(!stopped,'CHANNEL_STOPPED')
    ensure(!active,'CHANNEL_BUSY')
    active=true
    const fields=name==='kompas_run'?args.args:args
    let timer
    try{
      return await Promise.race([
        Promise.resolve().then(()=>invoke(name,args)),
        new Promise((_,reject)=>{timer=setTimeout(()=>reject(fail('MCP_TIMEOUT','MCP timeout')),timeoutMs)})
      ])
    }catch(cause){
      stopped=true
      const error=cause instanceof Error?cause:Error(String(cause))
      Object.assign(error,{tool:name==='kompas_run'?args.id:name,operation_id:fields?.operation_id??null,
        expected_revision:fields?.expected_revision??null,document_id:fields?.document_id??null,
        status:'outcome_unknown',retry_policy:'after_reconciliation'})
      throw error
    }finally{
      clearTimeout(timer)
      active=false
    }
  }
  return Object.assign(send,{stopped:()=>stopped})
}

export async function openHost(options={}){
  const paths=hostPaths(options)
  const timeout=options.timeoutMs??120000
  ensure(validMs(timeout),'INVALID_TIMEOUT')
  const child=spawn(paths.host,['--config',paths.config],{windowsHide:true,stdio:['pipe','pipe','ignore']})
  const lines=createInterface({input:child.stdout})
  let seq=0,pending,ended=false,closing=false
  const stop=error=>{
    ended=true
    pending?.reject(error)
    pending=null
  }
  const done=new Promise(resolve=>{
    child.once('error',e=>{stop(e);resolve(false)})
    child.once('exit',code=>{stop(fail('HOST_EXIT','Host exited'));resolve(code===0)})
  })
  child.stdin.on('error',stop)
  child.stdout.on('error',stop)
  lines.on('close',()=>stop(fail('HOST_EOF','Host EOF')))
  lines.on('line',line=>{
    if(ended||closing)return
    try{
      const answer=JSON.parse(line)
      if(!('id' in answer))return
      ensure(pending&&answer.id===seq,'RPC_ID')
      if(answer.error)throw fail('RPC_ERROR',answer.error.message)
      ensure(answer.result!=null,'RPC_RESULT')
      pending.resolve(answer.result)
      pending=null
    }catch(e){stop(e)}
  })
  const rpc=boundedInvoke((method,params)=>{
    ensure(!ended&&!closing&&!pending,'HOST_UNAVAILABLE')
    return new Promise((resolve,reject)=>{
      pending={resolve,reject}
      child.stdin.write(JSON.stringify({jsonrpc:'2.0',id:++seq,method,params})+'\n')
    })
  },timeout)
  async function close(){
    closing=true
    child.stdin.end()
    let timer
    const ok=await Promise.race([done,new Promise(resolve=>{
      timer=setTimeout(()=>resolve(false),Math.min(5000,timeout))
    })])
    clearTimeout(timer)
    if(!ok){
      // Never kill CAD or another owner's process.
      lines.close()
      child.stdout.destroy()
      child.stdin.destroy()
      child.unref()
    }
    return ok
  }
  try{
    const init=await rpc('initialize',{protocolVersion:'2025-06-18',capabilities:{},
      clientInfo:{name:'kontur',version:'1.13.0'}})
    const serverVersion=init.serverInfo?.version
    ensure(supported(serverVersion)&&(!paths.bundled||serverVersion===paths.bundledVersion),'MCP_VERSION')
    child.stdin.write(JSON.stringify({jsonrpc:'2.0',method:'notifications/initialized',params:{}})+'\n')
    const invoke=async(name,args={})=>{
      try{return await rpc('tools/call',{name,arguments:args})}
      catch(e){
        const fields=name==='kompas_run'?args.args:args
        throw Object.assign(e,{tool:name==='kompas_run'?args.id:name,operation_id:fields?.operation_id??null,
          document_id:fields?.document_id??null,expected_revision:fields?.expected_revision??null})
      }
    }
    return {invoke,close,stopped:rpc.stopped,paths,pid:child.pid,serverVersion}
  }catch(e){await close();throw e}
}

const freeCAD=()=>!/"(khome|kompas|kstudy)\.exe"/i.test(
  execFileSync('tasklist.exe',['/NH','/FO','CSV'],{windowsHide:true,timeout:10000}).toString())

// MarkinAndreyA (PR #1). Promise rejection reasons can even be undefined.
const asError=cause=>cause instanceof Error&&Object.isExtensible(cause)
  ? cause : new Error('Owned session failed',{cause})

// The caller owns the host. This function owns only the generation it acquired here.
export async function runOwned(host,task,available=freeCAD){
  const {invoke,stopped,paths,pid}=host
  const call=async(op,args={})=>guard(await invoke('kompas_'+op,args))
  const status=async()=> (await call('session_status')).result
  const clear=s=>s.host_pid===pid&&s.operations_needing_reconciliation===0&&
    s.this_host.document_state_unknown===false&&s.this_host.active_calls===0&&!s.this_host.releasing
  const first=await status()
  ensure(clear(first)&&first.can_acquire===true&&['free','released'].includes(first.session_state)&&
    first.this_host.owns_session===false,'SESSION_BUSY')
  const caps=await call('capabilities')
  ensure(compatible(caps)&&caps.result.server_version===host.serverVersion&&caps.result.host_pid===pid,'MCP_VERSION')
  allowedRoot(paths.folder,caps.result.writable_roots)
  ensure(available(),'CAD_BUSY')
  const owner=(await call('acquire_session')).result
  ensure(owner.acquired&&owner.new_generation&&owner.generation&&!owner.already_owner&&
    !owner.took_over_from_live_owner,'SESSION_ACQUIRE')
  const own=async()=>{
    const s=await status()
    ensure(clear(s)&&s.this_host.owns_session&&s.this_host.generation===owner.generation,'OWNERSHIP_LOST')
  }
  let app,result,error
  const proof={host:pid,mcp:host.serverVersion,initialState:first.session_state,owned:false,launched:false,exited:false,released:false}
  try{
    await own()
    proof.owned=true
    ensure(available(),'CAD_BUSY')
    const r=(await call('connect',{mode:'launch',make_visible:false,...uid()})).result
    ensure(r.ownership==='launched'&&r.application_id&&r.process_id,'APPLICATION_OWNER')
    app=r.application_id
    proof.launched=true
    proof.cad=r.version
    ensure(!r.visible&&r.version==='24.0.0.0'&&r.open_document_count===0,'APPLICATION_CONTEXT')
    await own()
    const dir=fs.mkdtempSync(join(paths.folder,'kontur96-'))
    result=await task({app,dir,invoke})
    ensure(!stopped(),'CHANNEL_STOPPED')
  }catch(e){error=asError(e)}
  if(!stopped()){
    try{
      await own()
      if(app){
        const d=(await call('disconnect',{application_id:app,close_owned_application:true,...uid()})).result
        proof.rescued=d.owned_instance_shutdown?.rescue_copies?.length??0
        ensure(d.disconnected&&d.owned_instance_shutdown?.process_exited,'SHUTDOWN_UNVERIFIED')
        proof.exited=true
        await own()
      }
      const r=(await call('release_session',uid())).result
      ensure(r.released&&r.released_by_this_request,'RELEASE_UNVERIFIED')
      const last=await status()
      ensure(clear(last)&&!last.this_host.owns_session&&last.session_state==='released','RELEASE_STATUS')
      proof.released=true
    }catch(e){
      const cleanup=asError(e)
      if(error)error.cleanup=cleanup.code??cleanup.message
      else error=cleanup
    }
  }
  if(error)throw Object.assign(error,{proof})
  return {result,proof}
}

export async function withOwnedSession(options,task){
  ensure(typeof task==='function','TASK_REQUIRED')
  const host=await openHost(options)
  let result
  try{result=await runOwned(host,task)}
  finally{
    const exited=await host.close()
    if(result)ensure(exited,'HOST_EXIT_UNVERIFIED')
  }
  return result
}

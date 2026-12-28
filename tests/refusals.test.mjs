import test from 'node:test'
import assert from 'node:assert/strict'
import {guard,client,checkedTransport,measureInvoke,brief,totals,summary} from '../kit/tools/kontur100.mjs'

const reply=(result,additional={})=>({isError:false,structuredContent:{
  status:'succeeded',contract_version:'1.0',result,...additional}})
const args={name:'LengthX',value:22,expected_revision:2}
const variable={name:'LengthX',value_after:22,revision_after:3,read_back_verified:true,rebuild_result:true}
const write={document_id:'D',operation_id:'R'}
const set={id:'kompas_set_variable',args:{...write,...args}}
const plan={scenario_version:1,on_error:'stop',checkpoint_policy:'none',steps:[
 {step_id:'change',tool:'kompas_set_variable',arguments:args},
 {step_id:'read',tool:'kompas_list_variables',arguments:{}}
]}
const run={id:'kompas_run_scenario',args:{...plan,...write}}
const scenario=()=>({scenario_version:1,status:'succeeded',failed_step:null,document_id_after:'D',
  partial_effects:['change'],restore:{attempted:false,succeeded:false},
  steps:[{step_id:'change',tool:'kompas_set_variable',status:'succeeded',result:{...variable},revision_after:3},
         {step_id:'read',tool:'kompas_list_variables',status:'succeeded',result:{variables:[]}}]})
const bad={checks:[{name:'readback',passed:false}]}
const refusal={code:'TEST_FAILURE',partial_effects:true,retry_policy:'never'}

async function rejected(raw,request=run){
  let sent=0
  const meter=measureInvoke(async()=>{sent++;return raw})
  const send=checkedTransport(meter)
  let error
  await assert.rejects(send('kompas_run',request),e=>{error=e;return e.status!=='succeeded'})
  assert.equal(brief(meter.rows,{accepted:true}).accepted,false)
  assert.equal(totals(meter.rows).failures,1)
  assert.equal(meter.rows[0].status,send.calls[0].status)
  assert.equal(error.operation_id,'R')
  await assert.rejects(send('kompas_run',set))
  assert.equal(sent,1)
  return error
}
test('successful scenario and completed effects are compatible',async()=>{
  const meter=measureInvoke(async()=>reply(scenario(),write))
  const send=checkedTransport(meter)
  assert.equal((await send('kompas_run',run)).result.status,'succeeded')
  assert.equal(brief(meter.rows,{accepted:true}).accepted,true)
  assert.equal(brief(meter.rows,{accepted:false}).accepted,false)
  assert.equal(brief([],{accepted:true}).accepted,false)
})
for(const [label,edit] of [
 ['failed plan',r=>r.status='failed'],
 ['failed step',r=>r.steps[1].status='failed'],
 ['skipped step',r=>r.steps[1].status='skipped'],
 ['cancelled step',r=>r.steps[1].status='cancelled'],
 ['unresolved step',r=>r.steps[0].status='outcome_unknown'],
 ['error despite success',r=>r.steps[1].error=refusal],
 ['failed marker',r=>r.failed_step='change'],
 ['missing step',r=>r.steps.pop()],
 ['unexpected step',r=>r.steps.push({...r.steps[0],step_id:'extra'})],
 ['duplicate step',r=>r.steps[1].step_id='change'],
 ['reordered steps',r=>r.steps.reverse()],
 ['different tool',r=>r.steps[1].tool='kompas_rebuild'],
 ['wrong document',r=>r.document_id_after='other'],
 ['failed plan verification',r=>r.verification=bad],
 ['failed step verification',r=>r.steps[0].verification=bad],
 ['failed nested result verification',r=>r.steps[0].result.verification=bad],
 ['failed rebuild',r=>r.steps[0].result.rebuild_result=false],
 ['failed readback',r=>r.steps[0].result.read_back_verified=false],
 ['wrong dimension',r=>r.steps[0].result.value_after=24],
 ['restore succeeded',r=>r.restore={attempted:true,succeeded:true}],
 ['restore failed',r=>r.restore={attempted:true,succeeded:false}]
])test('scenario stops on '+label,async()=>{
  const result=scenario()
  edit(result)
  const e=await rejected(reply(result,write))
  assert.equal(e.partial_effects,true)
  assert.deepEqual(e.completed_effects,['change'])
  assert.deepEqual(e.restore,result.restore)
})
for(const [label,extra,result] of [
 ['mismatched operation',{operation_id:'other'},{}],
 ['mismatched document',{document_id:'other'},{}],
 ['unchanged revision',{revision_after:2},{}],
 ['failed rebuild',{},{rebuild_result:false}],
 ['incorrect value',{},{value_after:20}],
 ['false string',{},{read_back_verified:'false'}],
 ['contradictory status',{error:refusal},{}],
 ['failed verification',{verification:bad},{}]
])test('single write rejects '+label,async()=>{
  await rejected(reply({...variable,...result},{...write,revision_after:3,...extra}),set)
})
test('realistic failure with effects, read-only status lookup, stopped writes',async()=>{
  const result=scenario()
  Object.assign(result,{failed_step:'read',status:'failed'})
  Object.assign(result.steps[1],{status:'failed',error:refusal})
  const meter=measureInvoke(async(_,q)=>q.id==='kompas_operation_status'
    ?reply({status:'failed',error:refusal}):{...reply(result,{...write,status:'failed',error:refusal}),isError:true})
  const send=checkedTransport(meter)
  await assert.rejects(send('kompas_run',run),{code:'TEST_FAILURE',status:'failed',failed_step:'read',
    retry_policy:'never',partial_effects:true,completed_effects:['change']})
  const info=await send('kompas_run',{id:'kompas_operation_status',args:{operation_id:'R'}})
  assert.equal(info.result.status,'failed')
  await assert.rejects(send('kompas_run',set))
  assert.deepEqual(meter.rows.map(r=>r.status),['failed','succeeded'])
  assert.equal(totals(meter.rows).failures,1)
})
test('guard exception cannot be charged as successful',async()=>{
  const meter=measureInvoke(async()=>guard(reply(null,{verification:bad})))
  await assert.rejects(meter('kompas_get_context',{}))
  assert.equal(totals(meter.rows).failures,1)
  assert.equal(meter.rows[0].response_status,'succeeded')
  assert.equal(brief(meter.rows,{accepted:true}).accepted,false)
})
test('raw guard rejects an embedded refusal even without tool metadata',()=>{
  const result=scenario()
  result.steps[0].status='failed'
  assert.throws(()=>guard(reply(result)),{failed_step:'change',partial_effects:true})
})
test('a write without an operation ID cannot bypass the stopped channel',async()=>{
  let calls=0
  const send=checkedTransport(async()=>{calls++;return reply(null,{status:'failed',error:refusal})})
  await assert.rejects(send('kompas_run',run))
  await assert.rejects(send('kompas_run',{id:set.id,args:{...args}}))
  assert.equal(calls,1)
})
test('reading an older failure never replaces the current document or revision',async()=>{
  const c=await client(async(op,q)=>{
    if(op==='kompas_capabilities')return reply({server_version:'0.24.0'})
    if(op==='kompas_open_document')return reply({id:'D'},{document_id:'D',revision_after:7})
    assert.deepEqual(q,{id:'kompas_operation_status',args:{operation_id:'earlier'}})
    return reply({status:'failed',error:refusal},{document_id:'B',revision_after:3})
  },'app')
  await c.op('open_document',{path:'mock.m3d'})
  assert.equal((await c.op('operation_status',{operation_id:'earlier'})).status,'failed')
  assert.equal(c.state.doc,'D')
  assert.equal(c.state.rev,7)
})
test('thrown succeeded never counts as success',async()=>{
  const meter=measureInvoke(async()=>{throw Object.assign(Error('rejected'),{status:'succeeded'})})
  await assert.rejects(meter('kompas_run',set))
  assert.equal(meter.rows[0].status,'outcome_unknown')
  assert.equal(totals(meter.rows).failures,1)
})
for(const server_version of ['0.21.1','0.24.0','0.25.0'])test('client latch and summary '+server_version,async()=>{
  let sends=0
  const invoke=async(op,q)=>{
    if(op==='kompas_capabilities')return reply({server_version})
    if(op==='kompas_open_document')return reply({id:'D'},{document_id:'D',revision_after:2})
    if(op==='kompas_get_context')return reply({id:'D',revision:3},{document_id:'D',revision_after:3})
    ++sends
    const result=scenario()
    result.steps[0].verification=bad
    return reply(result,{document_id:'D',operation_id:q.args.operation_id})
  }
  const c=await client(invoke,'app')
  await c.op('open_document',{path:'mock.m3d'})
  await assert.rejects(c.op('run_scenario',plan))
  assert.equal(c.state.rev,null)
  assert.throws(()=>summary(c.state.calls,{accepted:true}))
  assert.notEqual(c.calls.at(-1).status,'succeeded')
  await c.op('get_context',{detail:'minimal'})
  await assert.rejects(c.op('close_document',{dirty_policy:'refuse'}))
  await assert.rejects(c.op('set_variable',args))
  assert.equal(sends,1)
})

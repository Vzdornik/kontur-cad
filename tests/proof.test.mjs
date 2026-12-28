import test from 'node:test'
import assert from 'node:assert/strict'
import {existsSync,mkdtempSync,writeFileSync,rmSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {guard,measureInvoke,brief,checkedTransport,runTool} from '../kit/tools/kontur100.mjs'

const file = p=>fileURLToPath(new URL(p,import.meta.url))
const python=file('../kit/.venv/Scripts/python.exe')
test('proof | strict manifest, reference, native and session records',{skip:!existsSync(python)},()=>{
  const p=spawnSync(python,['-I','-B','-X','utf8',file('./proof_test.py')],{encoding:'utf8',windowsHide:true,timeout:90000})
  assert.equal(p.status,0,p.stderr+p.stdout)
})

test('insert_joint | reject null and duplicate reference before measuring',{skip:!existsSync(python)},t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-proof-'))
  t.after(()=>rmSync(cwd,{force:true,recursive:true}))
  for(const raw of ['null','{"status":"fail","status":"pass"}']){
    writeFileSync(join(cwd,'ref.json'),raw)
    const r=runTool('insert_joint',[file('../kit/examples/joint.json'),'--verify','.', '--reference','ref.json'],{cwd})
    assert.equal(r.code,1)
    assert.equal(r.decision,'finding')
    assert.equal(r.reference,undefined)
  }
})

const request={id:'kompas_set_variable',args:{document_id:'D',operation_id:'R',expected_revision:2,name:'LengthX',value:22}}
const reply=(checks)=>({isError:false,structuredContent:{status:'succeeded',operation_id:'R',document_id:'D',revision_after:3,
  verification:{checks:[{passed:true}]},result:{name:'LengthX',value_after:22,revision_after:3,read_back_verified:true,
    rebuild_result:true,verification:{checks}}}})
for(const [id,checks] of [['false',[{name:'readback',passed:false}]],['text',[{passed:'false'}]],
                          ['missing passed',[{}]],['null',null],['wrong shape',{}]]){
  test('single write | nested verification '+id,async()=>{
    const raw=reply(checks)
    const before=structuredClone(raw)
    const meter=measureInvoke(async()=>raw)
    const send=checkedTransport(meter)
    await assert.rejects(send('kompas_run',request),{code:'VERIFICATION_FAILED',status:'outcome_unknown'})
    await assert.rejects(send('kompas_run',request))
    assert.equal(meter.rows.length,1)
    assert.equal(meter.rows[0].status,'outcome_unknown')
    assert.equal(brief(meter.rows,{accepted:true}).accepted,false)
    assert.deepEqual(raw,before)
  })
}
test('single write | nested success or no nested report',()=>{
  const raw=reply([{passed:true}])
  assert.equal(guard(raw,request.id,request.args).status,'succeeded')
  delete raw.structuredContent.result.verification
  assert.equal(guard(raw,request.id,request.args).status,'succeeded')
})
test('operation_status | prior failed verification remains readable',async()=>{
  const raw=reply([{passed:false}])
  raw.structuredContent.result.status='failed'
  const meter=measureInvoke(async()=>raw)
  const send=checkedTransport(meter)
  const req={id:'kompas_operation_status',args:{operation_id:'R'}}
  const observed=await send('kompas_run',req)
  assert.equal(observed.result.status,'failed')
  assert.equal(meter.rows[0].status,'succeeded')
  raw.structuredContent.verification.checks[0].passed=false
  await assert.rejects(send('kompas_run',req),{code:'VERIFICATION_FAILED'})
})

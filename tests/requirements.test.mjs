import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,existsSync,rmSync,readFileSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
const file = s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe'), script=file('./requirements_test.py')
test('requirements | locks, wishes, motion, missing and unsupported evidence',{skip:!existsSync(py)},()=>{
  execFileSync(py,['-I','-B','-X','utf8',script],{windowsHide:true})
})
test('requirements | repeat from a pinned client and fail closed on stale inputs',{skip:!existsSync(py)},async t=>{
  const dir=mkdtempSync(join(tmpdir(),'kontur-requirements-'))
  t.after(()=>rmSync(dir,{force:true,recursive:true}))
  const opts={cwd:dir,windowsHide:true}
  execFileSync(py,['-I','-B','-X','utf8',script,'demo'],opts)
  execFileSync(process.execPath,[file('../kit/new-project.mjs'),'client'],opts)
  const {version,runTool}=await import(pathToFileURL(join(dir,'client/kontur.mjs')))
  assert.equal(version,'1.13.0')
  const src='demo/base.step',bad='demo/changed.step',card='demo/rules.json'
  const pin=createHash('sha256').update(readFileSync(join(dir,card))).digest('hex')
  const go=(name,step,prev,base=src,hash=pin)=>runTool('requirements',[step,'--card',card,
      '--reference',base,'--previous',prev,'--out',name,'--expect-card',hash],{cwd:dir})
  assert.equal(go('trial',bad,src).code,1)
  const result=JSON.parse(readFileSync(join(dir,'trial/report.json'),'utf8'))
  assert.equal(result.audit.changes.new,3)
  assert.equal(result.audit.card_sha256,pin)
  assert.equal(result.audit.outlines['1/2'].previous_id,'1/1')
  assert.equal(result.audit.previous_moves[0].status,'clear_samples')
  assert.equal(result.moves[0].status,'violation')
  assert.equal(result.scope,'requirements')
  assert.match(readFileSync(join(dir,'trial/index.html'),'utf8'),/Требования/)
  assert.equal(go('repaired',src,bad).code,0)
  assert.equal(go('trial',src,bad).code,2)
  assert.equal(go('wrong',bad,src,bad).code,2)
  assert(!existsSync(join(dir,'wrong')))
  const spec=JSON.parse(readFileSync(join(dir,card),'utf8'))
  spec.requirements.push({id:'extra',label:'unknown',level:'required',kind:'future'})
  const edited=JSON.stringify(spec)
  writeFileSync(join(dir,card),edited)
  assert.equal(go('tampered',src,src).code,2)
  assert(!existsSync(join(dir,'tampered')))
  const pending=go('pending',src,src,src,createHash('sha256').update(edited).digest('hex'))
  assert.equal(pending.code,2)
  assert.equal(pending.required.unverified,1)
  assert(existsSync(join(dir,'pending/index.html')))
})

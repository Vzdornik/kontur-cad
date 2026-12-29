import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,existsSync,rmSync,readFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'
const file = s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
test('groups | rotation, translation, contacts, budget, extreme hinge sizes',{skip:!existsSync(py)},()=>{
  execFileSync(py,['-I','-B','-X','utf8',file('./groups_test.py')],{windowsHide:true})
})
test('embedded_hinge | regenerate from new pinned project and verify group report',{skip:!existsSync(py)},async t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-hinges-'))
  t.after(()=>rmSync(cwd,{force:true,recursive:true}))
  execFileSync(process.execPath,[file('../kit/new-project.mjs'),'client'],{cwd,windowsHide:true})
  const {version,runTool}=await import(pathToFileURL(join(cwd,'client/kontur.mjs')))
  assert.equal(version,'1.13.0')
  const result=runTool('components',['--recipe','embedded_hinge','--out','case'],{cwd})
  assert.equal(result.code,0)
  const data=JSON.parse(readFileSync(join(cwd,'case/report.json')))
  assert.equal(data.library.bom[0].quantity,2)
  const m=data.moves[0]
  assert.equal(m.moving.length,1)
  assert.equal(m.fixed.length,3)
  assert.equal(m.samples.length,24)
  assert.equal(m.samples.at(-1).q,115)
  assert.equal(m.samples.at(-1).kind,'touch')
  assert.equal(m.samples.at(-1).pairs.length,3)
  assert.equal(data.audit.required.fail,0)
  assert.equal(data.audit.wish.unverified,1)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,existsSync,rmSync,readFileSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
const file = s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
test('components | seven recipes, limits, collision, shape and scale',{skip:!existsSync(py)},()=>{
  execFileSync(py,['-I','-B','-X','utf8',file('./components_test.py')],{windowsHide:true})
})
test('components | pinned project, substitutions and refusal on stale input',{skip:!existsSync(py)},async t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-nodes-'))
  t.after(()=>rmSync(cwd,{force:true,recursive:true}))
  execFileSync(process.execPath,[file('../kit/new-project.mjs'),'client'],{cwd,windowsHide:true})
  const {version,runTool}=await import(pathToFileURL(join(cwd,'client/kontur.mjs')))
  assert.equal(version,'1.13.0')
  const go=(...args)=>runTool('components',args,{cwd})
  const catalog=go('--list')
  assert.equal(Object.keys(catalog.items).length,9)
  const {card}=go('--template','seat')
  assert.equal(card.catalog_sha256,catalog.catalog_sha256)
  card.select.bearing='skf6000'
  const raw=JSON.stringify(card)
  writeFileSync(join(cwd,'node.json'),raw)
  const pin=createHash('sha256').update(raw).digest('hex')
  const args=['--card','node.json','--out','result']
  assert.equal(go(...args,'--expect-card','wrong').code,2)
  assert.equal(go(...args,'--expect-card',pin).code,0)
  const bom=JSON.parse(readFileSync(join(cwd,'result/bom.json')))
  assert.equal(bom.metrics_mm.pocket_d,26.2)
  assert.equal(go(...args).code,2)
  writeFileSync(join(cwd,'node.json'),raw.replace('{','{"recipe":"hinge",'))
  assert.equal(go('--card','node.json','--out','invalid').code,2)
  assert.equal(existsSync(join(cwd,'invalid')),false)
  assert.equal(go('--unknown').code,2)
})

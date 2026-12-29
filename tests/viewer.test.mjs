import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,existsSync,rmSync,readFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {execFileSync} from 'node:child_process'
const file = s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
test('viewer | geometry, translation, rotation, incomplete checks and invalid inputs',{skip:!existsSync(py)},()=>{
  execFileSync(py,['-I','-B','-X','utf8',file('./viewer_test.py')],{windowsHide:true})
})
test('viewer | pinned client, reports, missing source and existing destination',{skip:!existsSync(py)},async t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-viewer-'))
  t.after(()=>rmSync(cwd,{force:true,recursive:true}))
  const opts={cwd,windowsHide:true}
  execFileSync(py,['-I','-B','-X','utf8',file('./viewer_test.py'),'demo'],opts)
  execFileSync(process.execPath,[file('../kit/new-project.mjs'),'client'],opts)
  const {version,runTool}=await import(pathToFileURL(join(cwd,'client/kontur.mjs')))
  assert.equal(version,'1.13.0')
  const go=(...args)=>runTool('viewer',args,{cwd}).code
  const src='demo/assembly.step'
  assert.equal(go(src,'--out','plain'),0)
  assert.equal(go(src,'--out','plain'),2)
  assert.equal(go('absent.step','--out','none'),2)
  assert.equal(go(src,'--card','demo/scene.json','--compare','demo/b.step','--out','review'),1)
  const result=JSON.parse(readFileSync(join(cwd,'review/report.json')))
  assert.equal(result.moves[0].status,'violation')
  assert.equal(result.parts.length,2)
  assert(!('mesh' in result.parts[0]))
  assert(result.diff.stats.symmetric_mm3>383)
  assert(existsSync(join(cwd,'review/index.html')))
})

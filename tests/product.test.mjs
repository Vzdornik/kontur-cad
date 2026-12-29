import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,existsSync,rmSync,readFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {spawnSync} from 'node:child_process'
const file = s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
test('product | neutral kit, nested placements, windows and explicit bindings',{skip:!existsSync(py)},async t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-product-'))
  t.after(()=>rmSync(cwd,{force:true,recursive:true}))
  function run(code,cmd,...args){
    const p=spawnSync(cmd,args,{cwd,encoding:'utf8',timeout:120000,windowsHide:true})
    assert.equal(p.status,code,p.stdout+p.stderr)
    return p.stdout
  }
  const tests=['-I','-B','-X','utf8',file('./product_test.py')]
  run(0,py,...tests)
  run(0,py,...tests,'input')
  run(0,process.execPath,file('../kit/new-project.mjs'),'consumer')
  const {version,runTool}=await import(pathToFileURL(join(cwd,'consumer/kontur.mjs')))
  assert.equal(version,'1.13.0')
  const args=['input','--map','input/plan.json','--out','ok']
  const result=runTool('product',args,{cwd})
  assert.equal(result.code,0,JSON.stringify(result))
  assert.equal(result.counts.windows,1)
  assert.equal(runTool('product',args,{cwd}).code,3)
  const cli=JSON.parse(run(2,process.execPath,file('../kit/kontur.mjs'),'product','input','--out','inventory'))
  assert.equal(cli.decision,'unverified')
  assert.equal(cli.counts.mounted,0)
  assert.equal(cli.counts.unassigned,1)
  const report=JSON.parse(readFileSync(join(cwd,'ok/report.json'),'utf8'))
  assert.equal(report.status,'pass')
  assert.deepEqual(report.windows[0].bed_xy,[[9,8],[9,10]])
  for(const name of ['report.html','probes-1.json','map.csv'])assert.ok(existsSync(join(cwd,'ok',name)))
})

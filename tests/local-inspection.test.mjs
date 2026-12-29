import test from 'node:test'
import assert from 'node:assert/strict'
import {existsSync, mkdtempSync, readFileSync, rmSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath, pathToFileURL} from 'node:url'

const kit = fileURLToPath(new URL('../kit/', import.meta.url))
const python = join(kit, '.venv', 'Scripts', 'python.exe')
test('inspector | local bases, stepped bores, pinned client and CLI',
     {skip: !existsSync(python)}, async t => {
  const cwd = mkdtempSync(join(tmpdir(), 'kontur-tol-'))
  t.after(() => rmSync(cwd, {recursive:true, force:true}))
  const read = path => JSON.parse(readFileSync(join(cwd,path),'utf8'))
  function run(code, program, ...args) {
    const p = spawnSync(program, args, {cwd, encoding:'utf8', timeout:180000, windowsHide:true})
    assert.equal(p.status,code,p.stderr+p.stdout)
    return p.stdout
  }
  run(0,python,'-I','-B','-X','utf8',fileURLToPath(new URL('./local_inspection_test.py',import.meta.url)))
  run(0,python,'-I','-B','-X','utf8',join(kit,'examples/local_inspection.py'),'input')
  run(0,process.execPath,join(kit,'new-project.mjs'),'consumer')
  const {version, runTool} = await import(pathToFileURL(join(cwd,'consumer','kontur.mjs')))
  assert.equal(version,'1.13.0')
  for (const [model,spec,code,g,m] of [
    ['plate','spec',0,'pass','pass'], ['deep','spec',1,'fail','pass'],
    ['symmetric','ambiguous',2,'unverified','pass'], ['symmetric','selected',0,'pass','pass'],
    ['plate','spec',2,'pass','unverified'], ['plate','invalid',3]
  ]){
    const name=model+'-'+spec+'-'+code
    const args=['input/'+model+'.step','--spec','input/'+spec+'.json']
    if (m!=='unverified') args.push('--material','input/'+model+'-material.json')
    args.push('--out')
    const cli=JSON.parse(run(code,process.execPath,join(kit,'kontur.mjs'),'inspector',...args,name+'-cli'))
    const api=runTool('inspector',[...args,name+'-api'],{cwd})
    for (const result of [api,cli]){
      assert.equal(result.code,code)
      assert.equal(result.geometry_status,g)
      assert.equal(result.material_status,m)
    }
    if(code!==3){
      const report=read(name+'-api/report.json')
      assert.deepEqual(report,read(name+'-cli/report.json'))
      assert.equal(report.geometry_status,g)
      assert.equal(report.material_status,m)
    } else assert.equal(cli.reason,api.reason)
  }
})

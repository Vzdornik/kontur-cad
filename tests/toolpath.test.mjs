import test from 'node:test'
import assert from 'node:assert/strict'
import {existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath, pathToFileURL} from 'node:url'

const kit = fileURLToPath(new URL('../kit/', import.meta.url))
const python = join(kit, '.venv', 'Scripts', 'python.exe')
test('toolpath | path coverage, selected windows, pinned client and CLI',
     {skip: !existsSync(python)}, async t => {
  const cwd = mkdtempSync(join(tmpdir(), 'kontur-tol-'))
  t.after(() => rmSync(cwd, {recursive:true, force:true}))
  const read = path => JSON.parse(readFileSync(join(cwd,path),'utf8'))
  function run(code, program, ...args) {
    const p = spawnSync(program, args, {cwd, encoding:'utf8', timeout:180000, windowsHide:true})
    assert.equal(p.status,code,p.stderr+p.stdout)
    return p.stdout
  }
  run(0,python,'-I','-B','-X','utf8',fileURLToPath(new URL('./toolpath_test.py',import.meta.url)))
  run(0,python,'-I','-B','-X','utf8',join(kit,'examples/paths.py'),'input')
  run(0,process.execPath,join(kit,'new-project.mjs'),'consumer')
  const {version, runTool} = await import(pathToFileURL(join(cwd,'consumer','kontur.mjs')))
  assert.equal(version,'1.13.0')
  const bad = read('input/nominal.json')
  bad.checks = []
  writeFileSync(join(cwd,'input','invalid.json'),JSON.stringify(bad))
  for (const [name, code] of [['missing',1], ['nominal',0], ['arc',2], ['invalid',3]]) {
    const args = ['input/'+name+'.json','--out']
    const cli = JSON.parse(run(code,process.execPath,join(kit,'kontur.mjs'),'toolpath',...args,name+'-cli'))
    const api = runTool('toolpath',[...args,name+'-api'],{cwd})
    assert.equal(cli.code,code)
    assert.equal(api.code,code)
    assert.equal(api.decision,['pass','finding','unverified','error'][code])
    if (code===3) {
      assert.equal(cli.reason,api.reason)
      assert.ok(!existsSync(join(cwd,name+'-api')))
    } else {
      const report = read(name+'-api/report.json')
      assert.deepEqual(report, read(name+'-cli/report.json'))
      assert.equal(report.scope,'selected_print_paths')
      assert.equal(report.physical_verified,false)
      assert.deepEqual(readFileSync(join(cwd,name+'-cli','segments.csv')),readFileSync(join(cwd,name+'-api','segments.csv')))
    }
  }
})

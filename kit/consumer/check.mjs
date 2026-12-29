import assert from 'node:assert/strict'
import {mkdtempSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {execFileSync} from 'node:child_process'
import {version,measurePart,client,partSession,assembly} from './kontur.mjs'

assert.equal(version,'1.13.0')
assert.equal(typeof partSession,'function')
assert.equal(typeof assembly,'function')
const mock=v=>async name=>{
  assert.equal(name,'kompas_capabilities')
  return {structuredContent:{status:'succeeded',contract_version:'1.0',result:{server_version:v}}}
}
await client(mock('0.21.1'),'mock')
await client(mock('0.24.0'),'mock')
await client(mock('0.25.0'),'mock')
await assert.rejects(client(mock('0.26.0'),'mock'),/KompasMCP/)
await assert.rejects(client(mock('0.24.1'),'mock'),/KompasMCP/)
const path=join(mkdtempSync(join(tmpdir(),'kontur-rc-')),'plate.step')
execFileSync(process.env.KONTUR_PYTHON,['-I','-B',fileURLToPath(new URL('sample.py',import.meta.url)),path],{windowsHide:true})
const expected={bounds:[0,0,0,80,40,10],volume:32000-320*Math.PI,
  bores:[[16,20,8,'through',10],[64,20,8,'through',10]],
  sections:[{z:5,rectangles:[[0,0,80,40]],circles:[[16,20,8],[64,20,8]]}]}
const p=measurePart(path,expected)
const wrong=structuredClone(expected)
wrong.bores[0][0]+=1
assert.throws(()=>measurePart(path,wrong),e=>/bore|drill|hole|отверст|присад/i.test(String(e.stderr)))
console.log(JSON.stringify({version,controls:['MCP 0.21.1 mock','MCP 0.24.0 mock','MCP 0.25.0 mock','MCP 0.26.0 rejected','MCP 0.24.1 rejected','offset rejected'],
  volume:p.volume_mm3,bores:p.bores.length,cad:false}))

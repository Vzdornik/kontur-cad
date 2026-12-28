import test from 'node:test'
import assert from 'node:assert/strict'
import {existsSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {runTool} from '../kit/tools/commands.mjs'

const file = path => fileURLToPath(new URL(path,import.meta.url))
const python = file('../kit/.venv/Scripts/python.exe')
test('sheet | composition, quantity, orientation and refusal to mix modes',
     {skip:!existsSync(python)}, () => {
  const p = spawnSync(python,['-I','-B','-X','utf8',file('./composition_test.py')],
                      {encoding:'utf8',timeout:180000,windowsHide:true})
  assert.equal(p.status,0,p.stderr+p.stdout)
  assert.match(runTool('sheet',['--help']).help,/--composition/)
  const invalid = runTool('sheet',['--verify','drawing.zip','--composition','card.json'])
  assert.equal(invalid.code,3)
  assert.equal(invalid.scope,'assembly_composition')
  assert.match(invalid.reason,/--archive/)
})

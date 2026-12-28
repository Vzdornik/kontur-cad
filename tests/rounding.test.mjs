import test from 'node:test'
import assert from 'node:assert/strict'
import {existsSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'

const file = name => fileURLToPath(new URL(name,import.meta.url))
const python = file('../kit/.venv/Scripts/python.exe')
test('toolpath | Z precision, layer ambiguity, partial reads and window depth',
  {skip:!existsSync(python)}, () => {
    const p = spawnSync(python,['-I','-B','-X','utf8',file('./rounding_test.py')],
      {windowsHide:true,encoding:'utf8',timeout:30000})
    assert.equal(p.status,0,p.stderr+p.stdout)
  })

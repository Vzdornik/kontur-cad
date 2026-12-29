import test from 'node:test'
import {existsSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
const file=s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
test('slicer | dialects, objects, arcs, ambiguity, archives and acceptance',{skip:!existsSync(py)},()=>{
 execFileSync(py,['-I','-B','-X','utf8',file('./slicer_test.py')],{windowsHide:true})
})

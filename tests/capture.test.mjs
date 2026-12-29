import test from 'node:test'
import {existsSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
const file=s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
for (const name of ['geometry','selection','relative','planes','ambiguity','identity','split_wall','binding']){
 test('capture | '+name,{skip:!existsSync(py)},()=>{
   execFileSync(py,['-I','-B','-X','utf8',file('./capture_test.py'),'Capture.test_'+name],{windowsHide:true})
 })
}
